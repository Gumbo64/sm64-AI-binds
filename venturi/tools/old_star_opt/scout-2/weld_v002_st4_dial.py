#!/usr/bin/env python3
"""Sweep ~300 low-cost (0..18f) RNG variations before Star 4 + in V003 L6A1 against ALL 3 proven V003 tails!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def cam_yaw(g):
    ptr = struct.unpack("<I", g.read_memory(jc.JP["gCamera"], 4))[0]
    return struct.unpack("<h", g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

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
    _, us = jc.load_m64(jc.US_M64)
    hdr, v2 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64")
    _, v3s1 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v003_opt.m64")
    _, w23 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v002_to_v003_weld.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)

    # Find exact L5A1 start in w23 (around 7121)
    for i, p in enumerate(w23):
        g.step_game(p)
        if i > 7000 and s.level == 5 and s.area == 1:
            w23_l5 = i + 1
            break
    print(f"w23 L5A1 tail starts at {w23_l5} (len={len(w23)-w23_l5}), v3s1 L5A1 tail starts at 7334 (len={len(v3s1)-7334})")

    # Back up to f=6375 (right after DIALOG_142 closes in v002_fast_seed, BEFORE Mario runs to Racing Penguin DIALOG_56!)
    # Wait: even cleaner — back up to f=6643 (2f before ts=74 ends right before Star 4!) AND vary (walk_away_f, walk_dir, wait_f)!
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in v2[:6643]: g.step_game(p)
    sn_6643 = jc.dump_mutable(gen, g)
    st4_pos = (-7353.46, -5700.0, -6768.34)

    U3_START = 6798
    us_l6_l5 = list(us[U3_START:U3_START+296])
    tails = [
        ("v3s1", list(v3s1[7334:])),
        ("w23",  list(w23[w23_l5:])),
    ]

    # Collect ~200 fast (<= +20f) V002 endings with distinct L5A1 RNGs!
    # At f=6645 (ts=0), walk away in dir (d_ang) for walk_f frames (generates dust ticks every step!), wait wait_f frames, then walk into Star 4!
    v2_ends = []
    seen = set()
    for walk_f in range(0, 10):
        for wait_f in range(0, 12):
            if walk_f + wait_f > 18: continue
            for dir_pad in [(0,0,-127), (0,127,-80), (0,-127,-80), (0,127,0), (0,-127,0), (0x8000,0,-127), (0x4000,0,-127)]:
                if walk_f == 0 and dir_pad != (0,0,-127): continue
                jc.restore_mutable(gen, g, sn_6643)
                pads = []
                while s.time_stop != 0 and len(pads) < 10:
                    p = make_pad(0, 0, 0); pads.append(p); g.step_game(p)
                for t in range(walk_f):
                    p = make_pad(*dir_pad); pads.append(p); g.step_game(p)
                    if s.stars == 4: break
                for t in range(wait_f):
                    p = make_pad(0x2000, 0, 0); pads.append(p); g.step_game(p)
                    if s.stars == 4: break
                if s.stars == 3:
                    for t2 in range(45):
                        dx = st4_pos[0] - s.pos[0]; dz = st4_pos[2] - s.pos[2]
                        wy = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                        rel = ((wy - cam_yaw(g) + 32768) % 65536 - 32768) * math.pi / 32768.0
                        p = make_pad(0, max(-127,min(127,int(round(127*math.sin(rel))))), max(-127,min(127,int(round(-127*math.cos(rel))))))
                        pads.append(p); g.step_game(p)
                        if s.stars == 4: break
                if s.stars != 4: continue
                got_l6 = False
                for t3 in range(140):
                    p = make_pad(0x8000 if t3 % 2 == 0 else 0, 0, 0)
                    pads.append(p); g.step_game(p)
                    if s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                        got_l6 = True; break
                if not got_l6: continue
                v2_dur = 6643 + len(pads) - 4171
                if v2_dur > 2618: continue
                key = (s.rng, s.gt % 16)
                if key in seen: continue
                seen.add(key)
                # Advance through us_l6_l5 (296f) to L5A1!
                l6_pads = []
                ok_l5 = False
                for p in us_l6_l5:
                    l6_pads.append(p); g.step_game(p)
                    if s.level == 5 and s.area == 1: ok_l5 = True; break
                if not ok_l5: continue
                sn_l5 = jc.dump_mutable(gen, g)
                l5_rng = s.rng
                # Test BOTH proven V003 tails!
                for tname, tpads in tails:
                    jc.restore_mutable(gen, g, sn_l5)
                    cleared = False; used = 0
                    for idx, p in enumerate(tpads):
                        g.step_game(p); used = idx + 1
                        if s.stars == 5 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                            cleared = True; break
                    if cleared:
                        v3_dur = len(l6_pads) + used
                        comb = v2_dur + v3_dur
                        rd = rdist(s.rng, 0x4169)
                        print(f"  *** JACKPOT!! [{tname}] wf={walk_f} wt={wait_f} dir={dir_pad} -> V002={v2_dur}f ({v2_dur-2562:+d}f) + V003={v3_dur}f ({v3_dur-892:+d}f) = {comb}f ({comb-3454:+d}f vs US!! SAVED {3572-comb}f vs w23!!) l5=0x{l5_rng:04x} exit=0x{s.rng:04x} (rd4169={rd}) ***", flush=True)
                        v2_ends.append((comb, rd, v2_dur, v3_dur, s.rng, tname, list(v2[:6643]) + pads + l6_pads + tpads[:used]))

    print(f"\nTested {len(seen)} unique V002 endings (<= 2618f) -> {len(v2_ends)} FULL V002+V003 HITS!")
    if v2_ends:
        v2_ends.sort(key=lambda x: x[0])
        comb, rd, v2d, v3d, erng, tn, full = v2_ends[0]
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64"
        jc.save_m64(out_p, hdr, full)
        print(f"SAVED FASTEST: {out_p} len={len(full)} COMBINED={comb}f ({comb-3454:+d}f vs US, SAVED {3572-comb}f vs w23!) V002={v2d}f V003={v3d}f [{tn}] exit=0x{erng:04x}")

if __name__ == "__main__":
    main()
