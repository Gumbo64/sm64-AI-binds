#!/usr/bin/env python3
"""Polish v002_v003_welded_gt10.m64 (3,517f, exit=0x1fd7 rd4169=143!):
1) Check if DIALOG_58 can be closed faster than 201f (e.g. holding B / exact A-press timing on dialog pages!)
2) Check if 0..8f micro-tweaks right before Star 5 hit EXACT US exit_rng=0x4169 (rd4169=0)!
3) Measure #211 GT invariance on V002 and V002+V003!"""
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

def main():
    hdr, pads = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_gt10.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)

    # Locate exact DIALOG_58 start, ts==74 start, ts==0 live frame, Star 5 grab frame, and L6A1 exit!
    d58_f = ts74_f = live_f = st5_f = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if i > 7100 and d58_f is None and s.time_stop >= 64:
            d58_f = i
        if d58_f is not None and ts74_f is None and s.time_stop == 74:
            ts74_f = i
        if ts74_f is not None and live_f is None and s.time_stop == 0:
            live_f = i
        if live_f is not None and st5_f is None and s.stars == 5:
            st5_f = i
    print(f"gt10 len={len(pads)} comb={len(pads)-4171}f: d58={d58_f} ts74={ts74_f} (dialog={ts74_f-d58_f}f) live={live_f} (cutscene={live_f-ts74_f}f) st5={st5_f} (grab={st5_f-live_f}f) ex={len(pads)-st5_f}f exit_rng=0x{s.rng:04x} rd4169={rdist(s.rng, 0x4169)}")

    # 1) Test faster DIALOG_58 mash strategies (e.g. hold A+B, rapid A/B/Z, every-frame B+A toggle, etc.)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in pads[:d58_f]: g.step_game(p)
    sn_d58 = jc.dump_mutable(gen, g)
    # Print gDialogResponse / dialog progress by trying 12 button schedules
    schedules = [
        ("AB0",   lambda t: 0x8000 if t%2==0 else 0x4000),
        ("AB1",   lambda t: 0x4000 if t%2==0 else 0x8000),
        ("A_hold",lambda t: 0x8000),
        ("B_hold",lambda t: 0x4000),
        ("AB_h",  lambda t: 0xC000),
        ("A_3",   lambda t: 0x8000 if t%3==0 else 0),
        ("B_3",   lambda t: 0x4000 if t%3==0 else 0),
        ("AB_00", lambda t: 0xC000 if t%2==0 else 0),
        ("AB_01", lambda t: 0xC000 if t%2==1 else 0),
    ]
    for name, fn in schedules:
        jc.restore_mutable(gen, g, sn_d58)
        t74 = None; t0 = None
        for t in range(230):
            g.step_game(make_pad(fn(t) if t74 is None else 0, 0, 0))
            if t74 is None and s.time_stop == 74: t74 = t
            if t74 is not None and s.time_stop == 0: t0 = t; break
        print(f"  d58 sched {name:6s}: ts74@{t74} live@{t0}")

    # 2) From live_f, check grab+exit variations for BOTH faster total AND exact/near 0x4169!
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in pads[:live_f+1]: g.step_game(p)
    sn_live = jc.dump_mutable(gen, g)
    # Find Star 5 pos
    pool = jc.JP["gObjectPool"]; spos = None
    for i in range(240):
        base = pool + i * jc.OBJECT_SIZE
        if not (struct.unpack("<H", g.read_memory(base + 0x74, 2))[0] & 1): continue
        x, y, z = struct.unpack("<fff", g.read_memory(base + 0xA0, 12))
        if 2800 < x < 4100 and -4450 < y < -4200 and 4100 < z < 5400:
            spos = (x, y, z); break
    print(f"  Star 5 pos at live_f: {spos}")

    best_fast = (len(pads) - 4171, rdist(s.rng, 0x4169), None)
    best_rng = (99999, 99999, None)
    for j_delay in range(0, 12):
        for a_hold in (1, 2, 4, 8, 12):
            for mag in (127, 105, 85, 65):
                jc.restore_mutable(gen, g, sn_live)
                gpads = []; got = False
                for t in range(30):
                    sx, sy = steer_to(g, s, spos[0], spos[2], mag)
                    btn = 0x8000 if (j_delay <= t < j_delay + a_hold) else 0
                    p = make_pad(btn, sx, sy); gpads.append(p); g.step_game(p)
                    if s.stars == 5: got = True; break
                if not got: continue
                sn5 = jc.dump_mutable(gen, g)
                for ph in (0, 1):
                    jc.restore_mutable(gen, g, sn5)
                    ep = []
                    for t in range(140):
                        p = make_pad(0x8000 if t%2==ph else 0, 0, 0); ep.append(p); g.step_game(p)
                        if s.stars==5 and s.level==6 and s.area==1 and s.action==0x1926 and s.action_timer==1:
                            comb = live_f + 1 + len(gpads) + len(ep) - 4171
                            rd = rdist(s.rng, 0x4169)
                            if comb < best_fast[0]:
                                best_fast = (comb, rd, (j_delay, a_hold, mag, ph, s.rng, list(pads[:live_f+1]) + gpads + ep))
                            if rd < best_rng[0] and comb <= 3525:
                                best_rng = (rd, comb, (j_delay, a_hold, mag, ph, s.rng, list(pads[:live_f+1]) + gpads + ep))
                            break
    print(f"  best_fast: comb={best_fast[0]}f rd4169={best_fast[1]} cfg={best_fast[2][:5] if best_fast[2] else None}")
    print(f"  best_rng : rd4169={best_rng[0]} comb={best_rng[1]}f cfg={best_rng[2][:5] if best_rng[2] else None}")
    if best_fast[2] is not None and best_fast[0] < len(pads) - 4171:
        jc.save_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_gt10.m64", hdr, best_fast[2][5])
        jc.save_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64", hdr, best_fast[2][5])
        print(f"  UPDATED gt10/fast to comb={best_fast[0]}f!")

    # 3) Measure #211 GT invariance of V002 alone (from f=4171) AND full V002+V003 (from f=4171) on v002_v003_welded_gt10.m64!
    _, cur = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_gt10.m64")
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in cur[:4171]: g.step_game(p)
    sn4171 = jc.dump_mutable(gen, g)
    gt_base = s.gt; rng_base = s.rng
    v2_gt_ok = 0; v23_gt_ok = 0; v2_rng_ok = 0
    for i in range(16):
        jc.restore_mutable(gen, g, sn4171)
        g.memory.write(g.store, struct.pack("<I", gt_base + i), jc.JP["gGlobalTimer"])
        v2ok = False; v3ok = False
        for p in cur[4171:]:
            g.step_game(p)
            if not v2ok and s.stars == 4 and s.level == 6 and s.area == 1: v2ok = True
            if s.stars == 5 and s.level == 6 and s.area == 1: v3ok = True
        if v2ok: v2_gt_ok += 1
        if v3ok: v23_gt_ok += 1
    for i in range(10):
        jc.restore_mutable(gen, g, sn4171)
        g.memory.write(g.store, struct.pack("<H", (rng_base + i*173 + 91) & 0xFFFF), jc.JP["gRandomSeed16"])
        v2ok = False
        for p in cur[4171:6778]:
            g.step_game(p)
            if s.stars == 4 and s.level == 6 and s.area == 1: v2ok = True; break
        if v2ok: v2_rng_ok += 1
    print(f"  #211 GT invariance (16 consecutive GTs): V002={v2_gt_ok}/16, V002+V003={v23_gt_ok}/16 | V002 random RNG={v2_rng_ok}/10")

if __name__ == "__main__":
    main()
