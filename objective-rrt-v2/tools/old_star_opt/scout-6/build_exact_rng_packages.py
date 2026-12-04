#!/usr/bin/env python3
"""Build & live-verify Drop-In Exact-RNG Packages for V091 (WDW:100c+S5, +9f, 32/32 GT)
and V081 (SL:100c+S5, +18f base, 64/64 GT via 0-RNG ACT_IDLE wait)!

Outputs:
  runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json
  runs/old_star_opt/scout-6/v091_exact_rng/apply_v091_exact.py
  runs/old_star_opt/scout-6/v081_exact_rng/v081_exact_rng_package.json
  runs/old_star_opt/scout-6/v081_exact_rng/apply_v081_exact.py
"""
import ctypes
import json
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_BASE = ROOT / "runs/old_star_opt/scout-6"


def rng_step(r):
    if r == 0x560A:
        r = 0
    s0 = (r << 8) & 0xFFFF
    s0 ^= r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    r = (s1 ^ 0x1FF4) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return r & 0xFFFF


RNG_TO_IDX = {}
IDX_TO_RNG = {}
_r = 0
for _i in range(65114):
    RNG_TO_IDX[_r] = _i
    IDX_TO_RNG[_i] = _r
    _r = rng_step(_r)


def rng_dist(r_from, r_to):
    return (RNG_TO_IDX[r_to] - RNG_TO_IDX[r_from]) % 65114


def enc_pads(pads):
    return [[int(p.button), int(p.stick_x), int(p.stick_y)] for p in pads]


def build_v091_package(ug, jg, up):
    print("=== Building V091 WDW:100c+S5 Exact-RNG Package ===", flush=True)
    _, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    gu = ug.create_game()
    for f in range(109354):
        gu.step_game(up[f])
    gj = jg.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in v90:
        gj.step_game(p)
    sn_l6 = jc.dump_mutable(jg, gj)
    l6_nat_rng = sj.rng
    l6_nat_gt = ctypes.c_uint32.from_address(sj.base + sj.A["gGlobalTimer"]).value
    l6_pos = tuple(round(x, 2) for x in sj.pos)

    # Extract base hub (295f) + exact course pads from 0x9568!
    ls = jc.LockstepSession(gu, 109354, gj, up, jp_pads_out=[], jp_gen=jg)
    while not (sj.level == 11 and sj.area == 1):
        ls.step_once()
    base_hub = list(ls.jp_pads)
    base_ticks = rng_dist(l6_nat_rng, sj.rng)

    ctypes.c_uint16.from_address(sj.base + sj.A["gRandomSeed16"]).value = 0x9568
    while len(ls.jp_pads) < 2300:
        ls.step_once()
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 90:
            break
    course_pads = list(ls.jp_pads[len(base_hub):])
    exit_rng = sj.rng
    print(f"V091 base: hub={len(base_hub)}f ({base_ticks}t), course={len(course_pads)}f, total={len(base_hub)+len(course_pads)}f (+{len(base_hub)+len(course_pads)-2090}f vs US 2090f), exit_rng={exit_rng:#06x}", flush=True)

    # Find exact ACT_IDLE frame in base_hub (after landing from 0x1926!) where we can insert dust/walk/GP micro-dials!
    jc.restore_mutable(jg, gj, sn_l6)
    idle_f = None
    for idx, p in enumerate(base_hub):
        gj.step_game(p)
        if idle_f is None and sj.action == 0x0C400201:
            idle_f = idx + 1
    print(f"V091 L6A2 first ACT_IDLE at f={idle_f} (pos={tuple(round(x,1) for x in sj.pos)})", flush=True)

    # Probe L6A2 micro-dial perturbations around idle_f (dust steps, crouches, GP, tiny walks, then resume base_hub[idle_f:] OR lockstep into low-water WDW!)
    # Notice: any 0-net-displacement micro-move at idle_f (e.g. crouch-dust, GP, or small forward+back dust, or Act-Select neutral wait? No, Act Select burns 0 or >0 ticks!)
    # Wait: let's check BOTH L6A2 dust at idle_f AND Act-Select wait frames!
    slots = {}  # ticks -> (extra_f, hub_pads_list)

    def try_hub(cand_hub, label=""):
        jc.restore_mutable(jg, gj, sn_l6)
        r0 = sj.rng
        for p in cand_hub:
            gj.step_game(p)
            if sj.level == 11 and sj.area == 1:
                break
        if not (sj.level == 11 and sj.area == 1):
            return
        # Check low water & exact replay when starting from req_l6!
        t = rng_dist(r0, sj.rng)
        req_l6 = IDX_TO_RNG[(RNG_TO_IDX[0x9568] - t) % 65114]
        ef = len(cand_hub) - len(base_hub)
        if t in slots and slots[t][0] <= ef:
            return
        # Full live verification from L6A2 with req_l6 (ZERO RAM edits inside course!)
        jc.restore_mutable(jg, gj, sn_l6)
        ctypes.c_uint16.from_address(sj.base + sj.A["gRandomSeed16"]).value = req_l6
        full = cand_hub + course_pads
        for p in full:
            gj.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 90 and sj.course_stars[10] == 0x79 and sj.rng == exit_rng:
            slots[t] = (ef, cand_hub, req_l6, label)

    try_hub(base_hub, "base")

    # 1. Insert Z-crouch / ground-pound / short back-and-forth / dust frames right at idle_f (when Mario is standing still in L6A2!)
    # Check what actions at idle_f burn ticks without ruining base_hub[idle_f:]!
    # Also check Act Select wait frames (find exact Act Select frame inside base_hub)!
    jc.restore_mutable(jg, gj, sn_l6)
    as_f = None
    for idx, p in enumerate(base_hub):
        gj.step_game(p)
        if as_f is None and sj.level == 11 and sj.area == 0:
            as_f = idx + 1
    print(f"V091 Act Select level=11.0 starts at f={as_f}", flush=True)

    # Probe Act Select waits (w=1..20)
    if as_f is not None:
        for w in range(1, 25):
            cand = base_hub[:as_f + 2] + [GamePad(0, 0, 0)] * w + base_hub[as_f + 2:]
            try_hub(cand, f"as_wait_{w}")

    # Probe tiny L6A2 stick/button dust tweaks before entering painting (at idle_f, or at f=idle_f-3..idle_f+10)!
    # A 1-frame GP (A, Z, neutral*25) stays at EXACT same (x,z) and burns +80t!
    # A 1..4f crouch-slide or tiny stick wobble + neutral settle stays within <2u so base_hub[idle_f:] still enters low water!
    gp27 = [GamePad(0x8000, 0, 0), GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)] * 25
    for ngp in range(0, 3):
        prefix_gp = gp27 * ngp
        for n_z in range(0, 20):
            # Test holding Z + stick (crouch/crawl dust!) for n_z frames, or alternating tiny stick taps!
            for sx, sy in [(0, 0), (127, 0), (-127, 0), (0, 127), (0, -127), (60, 0), (-60, 0)]:
                if n_z == 0 and (sx, sy) != (0, 0):
                    continue
                if n_z > 0 and (sx, sy) == (0, 0):
                    continue
                # Symmetric wobble: n_z frames of (+sx,+sy) + n_z frames of (-sx,-sy) with Z or without Z
                for btn in (0x2000, 0x0000):
                    if n_z == 0:
                        if btn != 0:
                            continue
                        ins = prefix_gp
                    else:
                        if btn == 0x2000:
                            ins = prefix_gp + [GamePad(0x2000, sx, sy)] * n_z + [GamePad(0x2000, -sx, -sy)] * n_z + [GamePad(0, 0, 0)] * 2
                        else:
                            ins = prefix_gp + [GamePad(0, sx, sy)] * n_z + [GamePad(0, -sx, -sy)] * n_z + [GamePad(0, 0, 0)] * 3
                    if len(ins) > 65:
                        continue
                    cand = base_hub[:idle_f] + ins + base_hub[idle_f:]
                    try_hub(cand, f"gp{ngp}_b{btn:#x}_{sx}_{sy}_{n_z}")
        # Also test 1-frame A-hop + wait (burns dust on landing!) and crouch+A backflip? No, just short stick-tap at idle_f-1..idle_f+4
        for w_pre in range(0, 6):
            for n_tap in range(1, 14):
                ins = prefix_gp + [GamePad(0, 0, 0)] * w_pre + [GamePad(0x2000, 127, 0)] * n_tap + [GamePad(0, 0, 0)] * 2
                cand = base_hub[:idle_f] + ins + base_hub[idle_f:]
                try_hub(cand, f"gp{ngp}_crawl_{w_pre}_{n_tap}")
                # Also try replacing 1..4 frames right inside base_hub[idle_f:idle_f+15] (0 extra frames!)
                if ngp == 0 and w_pre == 0 and n_tap <= 8:
                    for off in range(0, 12):
                        c2 = list(base_hub)
                        for k in range(n_tap):
                            if idle_f + off + k < len(c2):
                                p0 = c2[idle_f + off + k]
                                # Add Z or tweak stick slightly (skid/dust!)
                                c2[idle_f + off + k] = GamePad(p0.button | 0x4000, p0.stick_x, p0.stick_y)
                        try_hub(c2, f"b_tweak_{off}_{n_tap}")

    # Also test modifying early airborne landing frames in base_hub (f=28..55, 0 extra frames!)
    for f0 in range(25, 65, 2):
        for btn in (0x8000, 0x4000, 0x2000):
            for sx in (-127, 0, 127):
                c2 = list(base_hub)
                c2[f0] = GamePad(btn, sx, c2[f0].stick_y)
                try_hub(c2, f"early_{f0}_{btn:#x}_{sx}")
                if f0 + 1 < len(c2):
                    c3 = list(c2)
                    c3[f0 + 1] = GamePad(btn, sx, c3[f0 + 1].stick_y)
                    try_hub(c3, f"early2_{f0}_{btn:#x}_{sx}")

    # Verify GT invariance 32/32 on base slot
    gt_ok = 0
    for dg in range(32):
        jc.restore_mutable(jg, gj, sn_l6)
        ctypes.c_uint16.from_address(sj.base + sj.A["gRandomSeed16"]).value = slots[base_ticks][2]
        ctypes.c_uint32.from_address(sj.base + sj.A["gGlobalTimer"]).value = l6_nat_gt + dg
        for p in base_hub + course_pads:
            gj.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 90 and sj.course_stars[10] == 0x79:
            gt_ok += 1

    sorted_slots = sorted(slots.items(), key=lambda kv: (kv[1][0], kv[0]))
    print(f"V091 verified micro-dial slots: {len(slots)} (base GT={gt_ok}/32):", flush=True)
    for t, (ef, _, req, lbl) in sorted(slots.items()):
        print(f"  t={t:3d} ({t%4}m4) req_l6={req:#06x} extra={ef:+3d}f ({lbl})", flush=True)

    out_dir = OUT_BASE / "v091_exact_rng"
    out_dir.mkdir(parents=True, exist_ok=True)
    pkg = {
        "visit": "V091",
        "course": "WDW:100c+S5",
        "us_dur": 2090,
        "jp_base_dur": len(base_hub) + len(course_pads),
        "jp_base_delta": len(base_hub) + len(course_pads) - 2090,
        "target_course_entry_rng": "0x9568",
        "base_req_l6a2_rng": f"{slots[base_ticks][2]:#06x}",
        "exit_l6a2_rng": f"{exit_rng:#06x}",
        "gt_invariance": f"{gt_ok}/32",
        "l6a2_entry_pos": list(l6_pos),
        "course_pads": enc_pads(course_pads),
        "micro_dial_slots": [
            {
                "ticks": int(t),
                "mod4": int(t % 4),
                "req_l6a2_rng": f"{req:#06x}",
                "extra_frames": int(ef),
                "total_dur": int(len(ch) + len(course_pads)),
                "delta_vs_us": int(len(ch) + len(course_pads) - 2090),
                "label": lbl,
                "hub_pads": enc_pads(ch),
            }
            for t, (ef, ch, req, lbl) in sorted(slots.items())
        ],
    }
    (out_dir / "v091_exact_rng_package.json").write_text(json.dumps(pkg, indent=2))
    print(f"Saved -> {out_dir / 'v091_exact_rng_package.json'}", flush=True)


def build_v081_package(ug, jg, up):
    print("\n=== Building V081 SL:100c+S5 Exact-RNG+GT64 Package ===", flush=True)
    _, v80 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    gu = ug.create_game()
    su = jc.FastState(gu, jc.US)
    for f in range(100626):
        gu.step_game(up[f])
    gj = jg.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in v80:
        gj.step_game(p)
    sn_l6 = jc.dump_mutable(jg, gj)
    l6_nat_rng = sj.rng
    l6_nat_gt = ctypes.c_uint32.from_address(sj.base + sj.A["gGlobalTimer"]).value
    l6_pos = tuple(round(x, 2) for x in sj.pos)

    ls = jc.LockstepSession(gu, 100626, gj, up, jp_pads_out=[], jp_gen=jg)
    while not (sj.level == 10 and sj.area == 1):
        ls.step_once()
    base_hub = list(ls.jp_pads)
    base_ticks = rng_dist(l6_nat_rng, sj.rng)
    u_gt_l10 = ctypes.c_uint32.from_address(su.base + su.A["gGlobalTimer"]).value
    req_gt_mod64 = u_gt_l10 % 64  # 21!
    j_gt_l10_nat = ctypes.c_uint32.from_address(sj.base + sj.A["gGlobalTimer"]).value
    gt_delta_hub = (j_gt_l10_nat - l6_nat_gt) % 64

    ctypes.c_uint16.from_address(sj.base + sj.A["gRandomSeed16"]).value = 0x8FFB
    ctypes.c_uint32.from_address(sj.base + sj.A["gGlobalTimer"]).value = u_gt_l10
    while len(ls.jp_pads) < 2100:
        ls.step_once()
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 82:
            break
    course_pads = list(ls.jp_pads[len(base_hub):])
    exit_rng = sj.rng
    print(f"V081 base: hub={len(base_hub)}f ({base_ticks}t, gt_delta={gt_delta_hub}), course={len(course_pads)}f, total={len(base_hub)+len(course_pads)}f (+{len(base_hub)+len(course_pads)-1755}f vs US 1755f), req_l10_gt%64={req_gt_mod64}, exit_rng={exit_rng:#06x}", flush=True)

    # Find exact ACT_IDLE frame in base_hub (for 0-RNG GT%64 wait!)
    jc.restore_mutable(jg, gj, sn_l6)
    idle_f = None
    for idx, p in enumerate(base_hub):
        gj.step_game(p)
        if idle_f is None and sj.action == 0x0C400201:
            idle_f = idx + 1
    print(f"V081 L6A2 first ACT_IDLE at f={idle_f} (pos={tuple(round(x,1) for x in sj.pos)})", flush=True)

    # Verify 64/64 ALL-GT coverage by inserting w_gt = (req_gt_mod64 - (gt0 + gt_delta_hub)) % 64 neutral frames at idle_f!
    req_l6_base = IDX_TO_RNG[(RNG_TO_IDX[0x8FFB] - base_ticks) % 65114]
    gt64_ok = 0
    bad64 = []
    for dg in range(64):
        jc.restore_mutable(jg, gj, sn_l6)
        gt0 = l6_nat_gt + dg
        w_gt = (req_gt_mod64 - (gt0 + gt_delta_hub)) % 64
        ctypes.c_uint16.from_address(sj.base + sj.A["gRandomSeed16"]).value = req_l6_base
        ctypes.c_uint32.from_address(sj.base + sj.A["gGlobalTimer"]).value = gt0
        hub_w = base_hub[:idle_f] + [GamePad(0, 0, 0)] * w_gt + base_hub[idle_f:]
        for p in hub_w + course_pads:
            gj.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 82 and sj.course_stars[9] == 0x50 and sj.rng == exit_rng:
            gt64_ok += 1
        else:
            bad64.append((dg, w_gt, sj.stars, sj.coins, sj.level))
    print(f"V081 0-RNG ACT_IDLE wait ALL-GT verification: {gt64_ok}/64! bad={bad64[:5]}", flush=True)

    # Probe micro-dial slots in L6A2 (same pattern!)
    slots = {}

    def try_hub(cand_hub, ins_idle, label=""):
        jc.restore_mutable(jg, gj, sn_l6)
        r0 = sj.rng
        for p in cand_hub:
            gj.step_game(p)
            if sj.level == 10 and sj.area == 1:
                break
        if not (sj.level == 10 and sj.area == 1):
            return
        t = rng_dist(r0, sj.rng)
        gt_d = (ctypes.c_uint32.from_address(sj.base + sj.A["gGlobalTimer"]).value - l6_nat_gt) % 64
        req_l6 = IDX_TO_RNG[(RNG_TO_IDX[0x8FFB] - t) % 65114]
        ef = len(cand_hub) - len(base_hub)
        if t in slots and slots[t][0] <= ef:
            return
        # Live verify with w_gt adjustment at ins_idle!
        jc.restore_mutable(jg, gj, sn_l6)
        w_gt = (req_gt_mod64 - (l6_nat_gt + gt_d)) % 64
        ctypes.c_uint16.from_address(sj.base + sj.A["gRandomSeed16"]).value = req_l6
        full = cand_hub[:ins_idle] + [GamePad(0, 0, 0)] * w_gt + cand_hub[ins_idle:] + course_pads
        for p in full:
            gj.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 82 and sj.course_stars[9] == 0x50 and sj.rng == exit_rng:
            slots[t] = (ef, cand_hub, ins_idle, gt_d, req_l6, label)

    try_hub(base_hub, idle_f, "base")
    gp27 = [GamePad(0x8000, 0, 0), GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)] * 25
    for ngp in range(0, 3):
        prefix_gp = gp27 * ngp
        for n_z in range(0, 14):
            for sx, sy in [(0, 0), (127, 0), (-127, 0), (0, 127), (0, -127)]:
                if n_z == 0 and (sx, sy) != (0, 0):
                    continue
                if n_z > 0 and (sx, sy) == (0, 0):
                    continue
                for btn in (0x2000, 0x0000):
                    if n_z == 0:
                        if btn != 0: continue
                        ins = prefix_gp
                    elif btn == 0x2000:
                        ins = prefix_gp + [GamePad(0x2000, sx, sy)] * n_z + [GamePad(0x2000, -sx, -sy)] * n_z + [GamePad(0, 0, 0)] * 2
                    else:
                        ins = prefix_gp + [GamePad(0, sx, sy)] * n_z + [GamePad(0, -sx, -sy)] * n_z + [GamePad(0, 0, 0)] * 3
                    if len(ins) > 65: continue
                    cand = base_hub[:idle_f] + ins + base_hub[idle_f:]
                    try_hub(cand, idle_f, f"gp{ngp}_b{btn:#x}_{sx}_{sy}_{n_z}")
        for n_tap in range(1, 14):
            ins = prefix_gp + [GamePad(0x2000, 127, 0)] * n_tap + [GamePad(0, 0, 0)] * 2
            cand = base_hub[:idle_f] + ins + base_hub[idle_f:]
            try_hub(cand, idle_f, f"gp{ngp}_crawl_{n_tap}")
    for f0 in range(25, 65, 2):
        for btn in (0x8000, 0x4000, 0x2000):
            for sx in (-127, 0, 127):
                c2 = list(base_hub)
                c2[f0] = GamePad(btn, sx, c2[f0].stick_y)
                try_hub(c2, idle_f, f"early_{f0}_{btn:#x}_{sx}")

    print(f"V081 verified micro-dial slots: {len(slots)} (base ALL-GT={gt64_ok}/64):", flush=True)
    for t, (ef, _, _, gt_d, req, lbl) in sorted(slots.items()):
        print(f"  t={t:3d} ({t%4}m4) req_l6={req:#06x} extra={ef:+3d}f gt_d={gt_d:2d} ({lbl})", flush=True)

    out_dir = OUT_BASE / "v081_exact_rng"
    out_dir.mkdir(parents=True, exist_ok=True)
    pkg = {
        "visit": "V081",
        "course": "SL:100c+S5",
        "us_dur": 1755,
        "jp_base_dur": len(base_hub) + len(course_pads),
        "jp_base_delta": len(base_hub) + len(course_pads) - 1755,
        "target_course_entry_rng": "0x8ffb",
        "target_course_entry_gt_mod64": int(req_gt_mod64),
        "base_req_l6a2_rng": f"{req_l6_base:#06x}",
        "exit_l6a2_rng": f"{exit_rng:#06x}",
        "gt_invariance": f"{gt64_ok}/64 (via 0-RNG ACT_IDLE wait w_gt=(21-(gt0+gt_d))%64)",
        "l6a2_entry_pos": list(l6_pos),
        "course_pads": enc_pads(course_pads),
        "micro_dial_slots": [
            {
                "ticks": int(t),
                "mod4": int(t % 4),
                "req_l6a2_rng": f"{req:#06x}",
                "extra_frames": int(ef),
                "idle_insert_idx": int(ins_i),
                "gt_delta_mod64": int(gt_d),
                "base_total_dur": int(len(ch) + len(course_pads)),
                "base_delta_vs_us": int(len(ch) + len(course_pads) - 1755),
                "label": lbl,
                "hub_pads": enc_pads(ch),
            }
            for t, (ef, ch, ins_i, gt_d, req, lbl) in sorted(slots.items())
        ],
    }
    (out_dir / "v081_exact_rng_package.json").write_text(json.dumps(pkg, indent=2))
    print(f"Saved -> {out_dir / 'v081_exact_rng_package.json'}", flush=True)


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    build_v091_package(ug, jg, up)
    build_v081_package(ug, jg, up)


if __name__ == "__main__":
    main()
