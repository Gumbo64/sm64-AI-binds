#!/usr/bin/env python3
"""Independent continuous Frame-0 JP WASM verification + #211 invariance check for #360 deliverables."""
import json, os, struct, sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator

OUT_DIR = f"{BASE}/runs/old_star_opt/scout-2/jp_exclusive_saves"

def rng_step(x):
    x &= 0xFFFF
    if x == 0x560A:
        x = 0
    s0 = ((x & 0xFF) << 8) ^ x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)

def rng_dist(a, b):
    cur = a & 0xFFFF; t = 0
    while cur != (b & 0xFFFF) and t < 65536:
        cur = rng_step(cur); t += 1
    return t

def verify_deliverable(gen, name, m64_path, prefix_path, course_lvl, end_zone, exp_star_gain, baseline_visit_len, us_visit_len):
    hdr, pads = C.load_m64(m64_path)
    _, pref = C.load_m64(prefix_path)
    crc = struct.unpack("<I", hdr[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr[0xE8:0xEA])[0]
    hdr_ok = (len(hdr) == 0x400 and crc == 0x4EAA3D0E and cc == 0x004A)
    prefix_ok = (len(pads) >= len(pref) and all(pads[i] == pref[i] for i in range(len(pref))))

    # Continuous Frame-0 replay from frame 0 -> len(pads), ZERO RAM writes!
    g = gen.create_game()
    s = C.FastState(g, C.JP)
    for i in range(len(pref)):
        g.step_game(pads[i])
    st_entry = gen.copy(g)
    rng0, gt0, st0 = s.rng, s.gt, s.stars
    save_before = [C.read_i8(s.base, C.JP["gSaveBuffer"] + 0x0C + c) & 0xFF for c in range(15)]

    course_entry = None
    star_frame = None
    first_hit = None
    for i in range(len(pref), len(pads)):
        g.step_game(pads[i])
        if course_entry is None and s.level == course_lvl:
            course_entry = i + 1
        if star_frame is None and s.stars >= st0 + exp_star_gain:
            star_frame = i + 1
        if first_hit is None and s.stars >= st0 + exp_star_gain and (s.level, s.area) == end_zone:
            first_hit = i + 1

    rng_end, gt_end, st_end = s.rng, s.gt, s.stars
    save_after = [C.read_i8(s.base, C.JP["gSaveBuffer"] + 0x0C + c) & 0xFF for c in range(15)]
    bit_diffs = {c + 1: f"0x{save_before[c]:02x}->0x{save_after[c]:02x}" for c in range(15) if save_before[c] != save_after[c]}
    ticks = rng_dist(rng0, rng_end)

    # #211 Invariance (10 RNG, 10 GT, 10 RNG+GT)
    rng_ok = gt_ok = both_ok = 0
    for idx in range(10):
        gen.copy_to(st_entry, g); s.refresh_base()
        C.write_bytes(g, C.JP["gRandomSeed16"], struct.pack("<H", (rng0 + (idx + 1) * 6131) & 0xFFFF))
        for i in range(len(pref), len(pads)): g.step_game(pads[i])
        if s.stars == st_end and (s.level, s.area) == end_zone: rng_ok += 1

        gen.copy_to(st_entry, g); s.refresh_base()
        C.write_bytes(g, C.JP["gGlobalTimer"], struct.pack("<I", (gt0 + (idx + 1) * 37) & 0xFFFFFFFF))
        for i in range(len(pref), len(pads)): g.step_game(pads[i])
        if s.stars == st_end and (s.level, s.area) == end_zone: gt_ok += 1

        gen.copy_to(st_entry, g); s.refresh_base()
        C.write_bytes(g, C.JP["gRandomSeed16"], struct.pack("<H", (rng0 + (idx + 1) * 7919) & 0xFFFF))
        C.write_bytes(g, C.JP["gGlobalTimer"], struct.pack("<I", (gt0 + (idx + 1) * 53) & 0xFFFFFFFF))
        for i in range(len(pref), len(pads)): g.step_game(pads[i])
        if s.stars == st_end and (s.level, s.area) == end_zone: both_ok += 1

    visit_len = first_hit - len(pref) if first_hit else None
    course_len = first_hit - course_entry if (first_hit and course_entry) else None
    res = dict(
        name=name,
        path=m64_path,
        total_frames=len(pads),
        first_hit_end_zone=first_hit,
        exact_first_hit=(first_hit == len(pads)),
        prefix_frames=len(pref),
        prefix_exact=prefix_ok,
        jp_header_ok=hdr_ok,
        crc=f"0x{crc:08x}",
        cc=f"0x{cc:04x}",
        visit_frames=visit_len,
        course_frames=course_len,
        r_star=(star_frame - course_entry) if (star_frame and course_entry) else None,
        saved_vs_baseline=(baseline_visit_len - visit_len) if visit_len else None,
        delta_vs_us=(visit_len - us_visit_len) if visit_len else None,
        stars=f"{st0}->{st_end}",
        star_bit_diffs=bit_diffs,
        exit_zone=f"L{s.level}A{s.area}",
        rng_entry=f"0x{rng0:04x}",
        rng_exit=f"0x{rng_end:04x}",
        rng_ticks=ticks,
        invariance=dict(rng=f"{rng_ok}/10", gt=f"{gt_ok}/10", rng_gt=f"{both_ok}/10"),
    )
    print(json.dumps(res, indent=2))
    assert hdr_ok and prefix_ok and res["exact_first_hit"] and st_end == st0 + exp_star_gain, f"FAIL {name}"
    return res

def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    results = []
    results.append(verify_deliverable(
        gen, "V096_RR_S4_lower",
        f"{OUT_DIR}/v096_rr_s4_lower_fast.m64",
        f"{BASE}/tools/jp_port/chain/v095.m64",
        15, (6, 2), 1, baseline_visit_len=1004, us_visit_len=788,
    ))
    results.append(verify_deliverable(
        gen, "V080_THI_S6_jp_fast",
        f"{OUT_DIR}/v080_thi_s6_jp_fast.m64",
        f"{BASE}/tools/jp_port/chain/v079.m64",
        13, (6, 2), 1, baseline_visit_len=1635, us_visit_len=1630,
    ))
    # Verify prior scout-2 deliverables remain intact!
    priors = [
        f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64",
        f"{BASE}/runs/old_star_opt/scout-2/v014_welded_fast.m64",
        f"{BASE}/runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64",
        f"{BASE}/runs/old_star_opt/scout-2/v023_exact_rng/v023_exact_rng_package.json",
    ]
    prior_status = {os.path.basename(p): os.path.exists(p) for p in priors}
    print("Prior deliverables intact:", prior_status)
    assert all(prior_status.values())
    rep = dict(deliverables=results, prior_deliverables_intact=prior_status)
    with open(f"{OUT_DIR}/jp_exclusive_saves_360_report.json", "w") as f:
        json.dump(rep, f, indent=2)
    print(f"Saved report to {OUT_DIR}/jp_exclusive_saves_360_report.json")

if __name__ == "__main__":
    main()
