#!/usr/bin/env python3
"""Independent Frame-0 continuous JP WASM verification + #211 invariance audit + V020..V022 chain check
for runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64 (copied from v019_sp4_best.m64).
"""
import shutil, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT  = f"{BASE}/runs/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator

def check_header(path):
    with open(path, "rb") as f:
        raw = f.read(0x400)
    crc1 = struct.unpack("<I", raw[0xE4:0xE8])[0]
    cc   = struct.unpack("<H", raw[0xE8:0xEA])[0]
    return len(raw), crc1, cc

def main():
    t0 = time.time()
    src = f"{OUT}/v019_sp4_best.m64"
    dst = f"{OUT}/v019_bob_100c_s2_welded_fast.m64"
    hdr_w19, w19 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v018_to_v019_weld.m64")
    _, src_pads = jc.load_m64(src)
    # Save with clean JP 0x400 header (crc1=0x4eaa3d0e, cc=0x004a)!
    jc.save_m64(dst, hdr_w19, src_pads)

    hlen, crc1, cc = check_header(dst)
    print(f"=== 1. HEADER CHECK ({dst}) ===", flush=True)
    print(f"  header=0x{hlen:x} crc1=0x{crc1:08x} (exp 0x4eaa3d0e) cc=0x{cc:04x} (exp 0x004a)", flush=True)
    assert hlen == 0x400 and crc1 == 0x4eaa3d0e and cc == 0x004a

    hdr_new, new = jc.load_m64(dst)

    # Prefix match against scout-1/v018_to_v019_weld.m64[:24076] (V018 exit!)
    V18_END = 24076
    match_v18 = sum(1 for a, b in zip(w19[:V18_END], new[:V18_END]) if a == b)
    print(f"=== 2. BIT-FOR-BIT PREFIX MATCH ===", flush=True)
    print(f"  v018_to_v019_weld[:{V18_END}]: {match_v18}/{V18_END} exact", flush=True)
    assert match_v18 == V18_END

    gen = SM64GameGenerator.from_file(jc.JP_ROM)

    # Check w19 baseline V019 exit state for exact star-mask comparison
    gw = gen.create_game(); sw = jc.FastState(gw, jc.JP)
    w19_l6 = None
    for i, p in enumerate(w19):
        gw.step_game(p)
        if i >= 26000 and w19_l6 is None and sw.stars >= 23 and sw.level == 6 and sw.area == 1 and sw.action == 0x1926:
            w19_l6 = i + 1
            w19_bob = sw.course_stars[0]
            w19_pos = sw.pos
            w19_rng = sw.rng
            w19_at  = sw.action_timer
            break
    print(f"  w19 baseline V019 exit: f={w19_l6} (dur={w19_l6-V18_END}f) bob=0x{w19_bob:02x} pos={tuple(round(v,1) for v in w19_pos)} act=0x{sw.action:x} at={w19_at} rng=0x{w19_rng:04x}", flush=True)

    # Continuous Frame-0 verification of new V019
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    st21 = st22 = st23 = l6 = None
    sn_v18 = None
    for i, p in enumerate(new):
        g.step_game(p)
        if i + 1 == V18_END:
            sn_v18 = jc.dump_mutable(gen, g)
            v18_st = (s.stars, s.level, s.area, s.action, s.course_stars[0], s.rng)
        if st21 is None and s.stars >= 21: st21 = i + 1
        if st22 is None and s.stars >= 22: st22 = i + 1
        if st23 is None and s.stars >= 23: st23 = i + 1
        if i >= 26000 and l6 is None and s.stars >= 23 and s.level == 6 and s.area == 1 and s.action == 0x1926:
            l6 = i + 1
    end_bob = s.course_stars[0]
    end_pos = s.pos
    end_rng = s.rng
    end_gt  = struct.unpack("<I", g.read_memory(jc.JP["gGlobalTimer"], 4))[0]
    end_at  = s.action_timer
    sn_v19_end = jc.dump_mutable(gen, g)
    print(f"=== 3. CONTINUOUS FRAME-0 VERIFICATION ===", flush=True)
    print(f"  V018 exit @{V18_END}: st={v18_st[0]} L{v18_st[1]}A{v18_st[2]} act=0x{v18_st[3]:x} bob=0x{v18_st[4]:02x} rng=0x{v18_st[5]:04x}", flush=True)
    print(f"  V019: len={len(new)} st22@{st22} st23@{st23} L6A1@{l6} (dur={l6-V18_END}f, vs_w19={l6-w19_l6:+d}f, vs_US={l6-V18_END-2769:+d}f)", flush=True)
    print(f"  Exit: L{s.level}A{s.area} st={s.stars} bob=0x{end_bob:02x} (exp 0x{w19_bob:02x}) act=0x{s.action:x} at={end_at} pos={tuple(round(v,1) for v in end_pos)} rng=0x{end_rng:04x} gt={end_gt}", flush=True)
    assert s.stars == 23 and s.level == 6 and s.area == 1 and s.action == 0x1926 and end_bob == w19_bob

    # === 4. #211 INVARIANCE AUDIT (10 RNG+GT + 5 GT-only at V018 exit f=24076) ===
    print(f"=== 4. #211 INVARIANCE AUDIT (at V018 exit f={V18_END}) ===", flush=True)
    v19_tail = new[V18_END:]
    rng_seeds = [0x1234, 0x5678, 0x9abc, 0xdef0, 0x2468, 0x1357, 0xaaaa, 0x5555, 0xbeef, 0xcafe]
    gt_offsets = [1, 7, 13, 29, 63, 100, 173, 251, 509, 1021]
    jc.restore_mutable(gen, g, sn_v18)
    base_gt = struct.unpack("<I", g.read_memory(jc.JP["gGlobalTimer"], 4))[0]
    rng_gt_pass = 0
    for r_seed, gt_off in zip(rng_seeds, gt_offsets):
        jc.restore_mutable(gen, g, sn_v18)
        g.memory.write(g.store, struct.pack("<H", r_seed), jc.JP["gRandomSeed16"])
        g.memory.write(g.store, struct.pack("<I", (base_gt + gt_off) & 0xFFFFFFFF), jc.JP["gGlobalTimer"])
        for p in v19_tail: g.step_game(p)
        ok = (s.stars == 23 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.course_stars[0] == w19_bob)
        if ok: rng_gt_pass += 1
    gt_only_pass = 0
    for gt_off in gt_offsets[:5]:
        jc.restore_mutable(gen, g, sn_v18)
        g.memory.write(g.store, struct.pack("<I", (base_gt + gt_off) & 0xFFFFFFFF), jc.JP["gGlobalTimer"])
        for p in v19_tail: g.step_game(p)
        ok = (s.stars == 23 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.course_stars[0] == w19_bob)
        if ok: gt_only_pass += 1
    print(f"  RNG+GT: {rng_gt_pass}/10 | GT-only: {gt_only_pass}/5", flush=True)

    # === 5. V020 -> V021 -> V022 CHAIN VERIFICATION ===
    print(f"=== 5. V020 -> V021 -> V022 CHAIN CHECK ===", flush=True)
    # Extract V020 from w19[w19_l6:], V021 & V022 from tools/jp_port/chain/v020..v022!
    v20_tail_w19 = w19[w19_l6:]
    _, c20 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v020.m64")
    _, c21 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v021.m64")
    _, c22 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v022.m64")
    v21_delta = c21[len(c20):]
    v22_delta = c22[len(c21):]

    for off in (0, -1, 1, -2, 2):
        jc.restore_mutable(gen, g, sn_v19_end)
        # Apply V020 from w19[w19_l6 + off:]
        seg20 = v20_tail_w19[max(0, off):] if off >= 0 else [w19[w19_l6 - 1]] * (-off) + v20_tail_w19
        for p in seg20: g.step_game(p)
        ok20 = (s.stars == 24 and s.level == 6 and s.area == 1 and s.action == 0x1926)
        st20 = (s.stars, s.level, s.area, hex(s.action), hex(s.course_stars[0]), hex(s.rng))
        if not ok20:
            print(f"  off={off:+d}: V020 FAIL {st20}", flush=True)
            continue
        for p in v21_delta: g.step_game(p)
        ok21 = (s.stars == 25 and s.level == 6 and s.area == 1 and s.action == 0x1926)
        st21_s = (s.stars, s.level, s.area, hex(s.action), hex(s.course_stars[0]), hex(s.rng))
        if not ok21:
            print(f"  off={off:+d}: V020 PASS {st20} -> V021 FAIL {st21_s}", flush=True)
            continue
        for p in v22_delta: g.step_game(p)
        ok22 = (s.stars == 26 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.course_stars[0] == 0x7f)
        st22_s = (s.stars, s.level, s.area, hex(s.action), hex(s.course_stars[0]), hex(s.rng))
        print(f"  off={off:+d}: V020 PASS -> V021 PASS -> V022 {'PASS!! (BoB 7/7 0x7f!)' if ok22 else 'FAIL'} | {st22_s} (total={len(new)+len(seg20)+len(v21_delta)+len(v22_delta)}f)", flush=True)
        if ok22:
            break

    print(f"Done in {time.time()-t0:.1f}s", flush=True)

if __name__ == "__main__":
    main()
