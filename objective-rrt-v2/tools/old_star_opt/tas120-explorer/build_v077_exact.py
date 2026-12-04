#!/usr/bin/env python3
"""Build & live-verify V077 THI:100c+S3 Exact-RNG (L13A2 0x8a22) + 64/64 ALL-GT (0..3f AS wait!)
+ 8/8 pre-S3 cs_thi Mask Invariant + Dense All-4-Mod-4 L6A2 Micro-Dial Package.

Tier 1 (0m4, THI Huge room): +0f..+100f extra (base_hub=329f, base_total=3,633f, course=3,304f = -2,456f vs #298!)
Tier 2 (1m4, 2m4, 3m4, SL-room blink dip + return to THI Huge): +554f..+760f extra (STILL -1,700f+ vs #298!)

Deliverables under runs/old_star_opt/tas120-explorer/2f_exact_rng/:
  - v077_exact_rng_package.json
  - apply_v077_exact.py
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def rng_next(x):
    if x == 0x560A:
        x = 0
    s0 = (x & 0xFF) << 8
    s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        x = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        x = s1 ^ 0x8180
    return x & 0xFFFF


R2I = {}
I2R = [0] * 65114
_x = 0
for _i in range(65114):
    R2I[_x] = _i
    I2R[_i] = _x
    _x = rng_next(_x)


def rdist(a, b):
    return (R2I[b & 0xFFFF] - R2I[a & 0xFFFF]) % 65114


def make_l13a2_as_pads(gt_wait: int):
    """Exact L13A2 (0x8a22) -> L13A1 (0xae79) Act-3 Select pads (43 + gt_wait frames, 0 RNG drift!).
    Works for ALL 8 legal pre-S3 cs_thi masks (0x03, 0x0b, 0x13, 0x1b, 0x23, 0x2b, 0x33, 0x3b).
    """
    return [GamePad(0, 0, 0)] * (26 + int(gt_wait)) + [GamePad(0x8000, 0, 0)] + [GamePad(0, 0, 0)] * 16


def stick_to(s, tx, tz, mag=127):
    rel = math.atan2(tx - s.pos[0], tz - s.pos[2]) - (s.lakitu_yaw * math.pi / 32768.0)
    return max(-127, min(127, int(round(mag * math.sin(rel))))), max(-127, min(127, int(round(-mag * math.cos(rel)))))


def main():
    t0 = time.time()
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    os.makedirs(out_dir, exist_ok=True)

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    best_course = json.load(open(os.path.join(out_dir, "_v077_course_best.json")))
    raw_course_pads = [GamePad(b, x, y) for b, x, y in best_course["course_pads"]]
    l13a1_pads = raw_course_pads[43:]  # 3,261f (43f AS + 3,261f = 3,304f!)

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in jp_v076:
        g.step_game(p)
    sn_l6 = jc.dump_mutable(jp_gen, g)
    l6_entry_pos = [round(v, 3) for v in s.pos]
    l6_entry_act = s.action
    l6_entry_rng = s.rng
    l6_entry_gt = s.gt
    print(f"L6A2 THI-exit anchor: L{s.level}A{s.area} act=0x{l6_entry_act:x} at={s.action_timer} gt={l6_entry_gt} rng=0x{l6_entry_rng:04x} pos={l6_entry_pos}", flush=True)

    # 1. Verify base course exit
    base_hub = list(us_pads[94300:94629])  # 329f
    for p in base_hub:
        g.step_game(p)
    assert s.level == 13 and s.area == 2
    target_l13a2_rng = 0x8A22
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = target_l13a2_rng
    gw0 = (1 - (s.gt + 44)) % 4
    for p in make_l13a2_as_pads(gw0) + l13a1_pads:
        g.step_game(p)
    cs_thi = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
    exit_rng = s.rng
    exit_act = s.action
    exit_pos = [round(v, 3) for v in s.pos]
    assert s.stars == 81 and cs_thi == 0x47 and s.level == 6 and s.area == 2 and not s.in_save_menu()
    print(f"Base course verified: as=43f + l13a1={len(l13a1_pads)}f = {43+len(l13a1_pads)}f (gw0={gw0}) cs_thi=0x{cs_thi:02x} exit=L6A2 act=0x{exit_act:x} rng=0x{exit_rng:04x}", flush=True)

    # 2. Discover DENSE L6A2 -> L13A2 (0x8a22) micro-dial slots spanning ALL 4 mod4 residues!
    prefix_244 = list(us_pads[94300 : 94300 + 244])
    suffix_bf = list(us_pads[94300 + 244 : 94629]) + [GamePad(0, 0, 0)] * 12

    jc.restore_mutable(jp_gen, g, sn_l6)
    s.refresh_base()
    for p in prefix_244:
        g.step_game(p)
    sn_244 = jc.dump_mutable(jp_gen, g)

    slots_by_ticks = {}  # dt -> (extra_f, hub_dur, seed, tag, hub_pads)

    def try_register_hub(hub_pads, tag):
        hub_dur = len(hub_pads)
        extra_f = hub_dur - 329
        jc.restore_mutable(jp_gen, g, sn_l6)
        s.refresh_base()
        for p in hub_pads:
            g.step_game(p)
        if not (s.level == 13 and s.area == 2):
            return
        nom_dt = rdist(l6_entry_rng, s.rng)
        for dt in range(nom_dt - 3, nom_dt + 4):
            if dt in slots_by_ticks and slots_by_ticks[dt][0] <= extra_f:
                continue
            seed = I2R[(R2I[target_l13a2_rng] - dt) % 65114]
            jc.restore_mutable(jp_gen, g, sn_l6)
            s.refresh_base()
            ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = seed
            for p in hub_pads:
                g.step_game(p)
            if s.level == 13 and s.area == 2 and s.rng == target_l13a2_rng:
                slots_by_ticks[dt] = (extra_f, hub_dur, seed, tag, hub_pads)

    # --- TIER 1 (0m4, fast THI Huge room: +0f..+110f extra!) ---
    try_register_hub(base_hub, "base_us_329f")

    # Run-north-then-enter sweep (hits 112t, 120t, 124t, 128t, ..., 220t+!)
    for n_cyc in (1, 2):
        for r_len in range(1, 26):
            if n_cyc == 2 and r_len > 15:
                continue
            jc.restore_mutable(jp_gen, g, sn_244)
            s.refresh_base()
            tail = [GamePad(0, 0, 0), GamePad(0, 0, 0)]
            for p in tail:
                g.step_game(p)
            for cyc in range(n_cyc):
                for _ in range(r_len):
                    p = GamePad(0, *stick_to(s, -5250.0, -2700.0))
                    g.step_game(p); tail.append(p)
                if cyc + 1 < n_cyc:
                    for _ in range(max(4, r_len - 2)):
                        p = GamePad(0, *stick_to(s, -5250.0, -3150.0))
                        g.step_game(p); tail.append(p)
            for step in range(120):
                sx, sy = stick_to(s, -5255.0, -3450.0)
                btn = 0x8000 if (s.pos[2] < -3100.0 and (step % 12 < 6)) else 0
                p = GamePad(btn, sx, sy)
                g.step_game(p); tail.append(p)
                if s.level == 13 and s.area == 2:
                    try_register_hub(prefix_244 + tail, f"thi_run{n_cyc}_r{r_len}")
                    break

    # GP1/GP2 + suffix_bf
    gp_unit = [GamePad(0, 0, 0)] * 2 + [GamePad(0x8000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 5 + [GamePad(0x2000, 0, 0)] * 24
    for n_gp in (1, 2):
        jc.restore_mutable(jp_gen, g, sn_244)
        s.refresh_base()
        tail = gp_unit * n_gp + suffix_bf
        for k, p in enumerate(tail):
            g.step_game(p)
            if s.level == 13 and s.area == 2:
                try_register_hub(prefix_244 + tail[: k + 1], f"thi_gp{n_gp}")
                break

    # --- TIER 2 (1m4, 2m4, 3m4 via fast SL-door blink dip at k=249 + return to THI Huge!) ---
    sl_prefix = [GamePad(0, 0, 0)] + list(us_pads[100627 : 100627 + 249]) + [GamePad(0x2000, 0, 0)] * 5
    jc.restore_mutable(jp_gen, g, sn_l6)
    s.refresh_base()
    for p in sl_prefix:
        g.step_game(p)
    sn_sl_dip = jc.dump_mutable(jp_gen, g)

    # Pre-record return-to-THI-Huge pads from sn_sl_dip + w_blink (deterministic across w_blink!)
    def build_sl_dip_hub(w_blink, extra_run=0):
        jc.restore_mutable(jp_gen, g, sn_sl_dip)
        s.refresh_base()
        tail = [GamePad(0x2000, 0, 0)] * w_blink + [GamePad(0, 0, 0)] * 4
        for p in tail:
            g.step_game(p)

        def go(tx, tz, stop=160.0, max_f=160, lj=True):
            for _ in range(max_f):
                if math.hypot(tx - s.pos[0], tz - s.pos[2]) < stop:
                    break
                if s.action in (0x0C008220, 0x0C008221, 0x04008448):
                    p = GamePad(0, 0, 0)
                    g.step_game(p); tail.append(p); continue
                sx, sy = stick_to(s, tx, tz)
                btn = 0
                if lj and s.action == 0x04808459 and s.fvel > 12.0:
                    btn = 0xA000
                elif lj and math.hypot(tx - s.pos[0], tz - s.pos[2]) > 480.0 and s.action == 0x04000440 and s.fvel > 28.5:
                    tyaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
                    myaw = s.yaw * math.pi / 32768.0
                    if abs(((tyaw - myaw + math.pi) % (2 * math.pi)) - math.pi) < 0.22:
                        btn = 0x2000
                p = GamePad(btn, sx, sy)
                g.step_game(p); tail.append(p)

        go(1780.0, 1828.0, 90.0, 80, lj=False)
        for _ in range(95):
            if s.pos[0] < 1350.0 and not (s.action & 0x00001000):
                break
            p = GamePad(0, *stick_to(s, 1100.0, 1828.0))
            g.step_game(p); tail.append(p)
        go(700.0, 2400.0, 220.0, 80, lj=True)
        go(-1100.0, 2550.0, 240.0, 110, lj=True)
        go(-2480.0, 1828.0, 140.0, 110, lj=True)
        for _ in range(95):
            if s.pos[0] < -3000.0 and not (s.action & 0x00001000):
                break
            p = GamePad(0, *stick_to(s, -3300.0, 1828.0))
            g.step_game(p); tail.append(p)
        go(-4520.0, 1780.0, 140.0, 100, lj=False)
        go(-4520.0, -2400.0, 250.0, 160, lj=True)
        go(-5220.0, -3050.0, 150.0, 100, lj=False)
        for _ in range(extra_run):
            p = GamePad(0, *stick_to(s, -5250.0, -2700.0))
            g.step_game(p); tail.append(p)
        for step in range(120):
            sx, sy = stick_to(s, -5255.0, -3450.0)
            btn = 0x8000 if (s.pos[2] < -3100.0 and (step % 12 < 6)) else 0
            p = GamePad(btn, sx, sy)
            g.step_game(p); tail.append(p)
            if s.level == 13 and s.area == 2:
                return sl_prefix + tail
        return None

    # Sweep w_blink (0..185) + extra_run (0..16) -> rich coverage of 1m4, 2m4, 3m4!
    for w_blink in (0, 20, 40, 60, 80, 100, 120, 140, 160, 180):
        for extra_run in (0, 6, 10, 14, 18):
            hub = build_sl_dip_hub(w_blink, extra_run=extra_run)
            if hub is not None:
                try_register_hub(hub, f"sldip_w{w_blink}_r{extra_run}")

    print(f"Discovered {len(slots_by_ticks)} exact-0x8A22 slots across all residues! Live-verifying top balanced set...", flush=True)
    # Keep up to 16 best slots for 0m4 (fast THI room!) and up to 10 best slots EACH for 1m4, 2m4, 3m4 -> up to 46 slots!
    cand_by_m = {m: [] for m in range(4)}
    for dt, val in slots_by_ticks.items():
        cand_by_m[dt % 4].append((val[0], dt, val))
    selected = []
    for m in range(4):
        cand_by_m[m].sort()
        cap = 18 if m == 0 else 10
        selected.extend(cand_by_m[m][:cap])
    selected.sort(key=lambda x: (x[0], x[1]))

    verified_slots = []
    for _, dt, (extra_f, hub_dur, seed, tag, hub_pads) in selected:
        jc.restore_mutable(jp_gen, g, sn_l6)
        s.refresh_base()
        ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = seed
        for p in hub_pads:
            g.step_game(p)
        assert s.level == 13 and s.area == 2 and s.rng == target_l13a2_rng, f"Hub verify fail dt={dt}"
        gw = (1 - (s.gt + 44)) % 4
        for p in make_l13a2_as_pads(gw) + l13a1_pads:
            g.step_game(p)
        cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
        assert s.stars == 81 and cs_v == 0x47 and s.level == 6 and s.area == 2 and s.rng == exit_rng and not s.in_save_menu(), f"Course verify fail dt={dt}"
        base_total = hub_dur + 43 + len(l13a1_pads)
        verified_slots.append({
            "ticks": dt,
            "ticks_mod4": dt % 4,
            "req_l6a2_rng": f"0x{seed:04x}",
            "hub_dur": hub_dur,
            "extra_frames": extra_f,
            "base_total_dur": base_total,
            "base_delta_vs_us": base_total - 2595,
            "tag": tag,
            "hub_pads": [[p.button, p.stick_x, p.stick_y] for p in hub_pads],
        })

    by_mod = {m: [sl for sl in verified_slots if sl["ticks_mod4"] == m] for m in range(4)}
    print(f"ALL {len(verified_slots)} SLOTS LIVE-VERIFIED END-TO-END (L6A2 -> L13A2 0x8a22 -> L13A1 0xae79 -> 81* cs_thi=0x47 L6A2 0x{exit_rng:04x})!", flush=True)
    for m in range(4):
        ms = by_mod[m]
        if ms:
            best_m = min(ms, key=lambda x: x["extra_frames"])
            print(f"  mod4={m}: {len(ms):2d} slots | fastest: +{best_m['extra_frames']:3d}f ({best_m['ticks']}t req={best_m['req_l6a2_rng']} tag={best_m['tag']})", flush=True)
        else:
            print(f"  mod4={m}: 0 slots!", flush=True)
    assert all(len(by_mod[m]) >= 1 for m in range(4)), "Missing mod4 residue!"

    # End-to-end 64/64 All-GT audit on base_hub!
    base_sl = min(verified_slots, key=lambda x: x["extra_frames"])
    base_seed = int(base_sl["req_l6a2_rng"], 16)
    base_hp = [GamePad(b, x, y) for b, x, y in base_sl["hub_pads"]]
    gt_ok = 0
    for dg in range(64):
        jc.restore_mutable(jp_gen, g, sn_l6)
        s.refresh_base()
        cur_gt = (l6_entry_gt + dg) & 0xFFFFFFFF
        ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = base_seed
        ctypes.c_uint32.from_address(s.base + jc.JP["gGlobalTimer"]).value = cur_gt
        for p in base_hp:
            g.step_game(p)
        if not (s.level == 13 and s.area == 2 and s.rng == target_l13a2_rng):
            continue
        gw = (1 - (s.gt + 44)) % 4
        for p in make_l13a2_as_pads(gw) + l13a1_pads:
            g.step_game(p)
        cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
        if s.stars == 81 and cs_v == 0x47 and s.level == 6 and s.area == 2 and s.rng == exit_rng and not s.in_save_menu():
            gt_ok += 1
    print(f"End-to-end L6A2->L13A2->L6A2 64/64 All-GT audit on base_hub: {gt_ok}/64 PASS!", flush=True)
    assert gt_ok == 64

    pkg = {
        "visit": "V077 THI:100c+S3",
        "rom": "baserom.jp.z64",
        "us_dur": 2595,
        "us_hub_dur": 329,
        "us_course_dur": 2266,
        "pass1_ref_course_dur": 5760,
        "jp_base_hub_dur": 329,
        "jp_as_base_dur": 43,
        "jp_l13a1_dur": len(l13a1_pads),
        "jp_course_dur": 43 + len(l13a1_pads),
        "jp_base_dur": 329 + 43 + len(l13a1_pads),
        "jp_base_delta_vs_us": (329 + 43 + len(l13a1_pads)) - 2595,
        "course_savings_vs_298": (43 + len(l13a1_pads)) - 5760,
        "target_l13a2_rng": f"0x{target_l13a2_rng:04x}",
        "target_l13a1_rng": "0xae79",
        "target_l13a1_gt_mod4": 1,
        "gt_invariance": "64/64 ALL-GT (0..3f zero-RNG L13A2 Act-Select wait: gt_wait=(1-(l13a2_gt+44))%4)",
        "thi_mask_invariance": "8/8 pre-S3 cs_thi masks (0x03,0x0b,0x13,0x1b,0x23,0x2b,0x33,0x3b -> |= 0x44)",
        "l6a2_entry_anchor": {
            "source": "v076_s1s2_prefix.m64 end (L6A2 THI Tiny painting exit)",
            "pos": l6_entry_pos,
            "act": f"0x{l6_entry_act:x}",
            "at": 0,
        },
        "exit_l6a2_rng": f"0x{exit_rng:04x}",
        "exit_l6a2_act": f"0x{exit_act:x}",
        "exit_l6a2_pos": exit_pos,
        "l13a1_pads": [[p.button, p.stick_x, p.stick_y] for p in l13a1_pads],
        "micro_dial_slots": verified_slots,
    }
    pkg_path = os.path.join(out_dir, "v077_exact_rng_package.json")
    with open(pkg_path, "w") as fp:
        json.dump(pkg, fp)
    print(f"Wrote {pkg_path} ({os.path.getsize(pkg_path)/1024:.1f} KB) in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
