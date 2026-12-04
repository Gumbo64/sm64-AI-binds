#!/usr/bin/env python3
"""Build & live-verify V081 SL:100c+S5 Exact-RNG + 64/64 ALL-GT + Dense Multi-Residue L6A2 Micro-Dial Package.
Deliverables under runs/old_star_opt/tas120-explorer/2f_exact_rng/:
  - v081_exact_rng_package.json
  - apply_v081_exact.py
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


def make_as_pads(gt_wait: int):
    if gt_wait == 0:
        return (
            [GamePad(0, 0, 0)] * 25
            + [GamePad(0x8000, 0, 0), GamePad(0x1000, -128, 0)]
            + [GamePad(0, 0, 0)] * 16
            + [GamePad(0x0004, 0, 0)]
        )
    return (
        [GamePad(0, 0, 0)] * (26 + gt_wait)
        + [GamePad(0x8000, 0, 0), GamePad(0x1000, -128, 0)]
        + [GamePad(0, 0, 0)] * 15
        + [GamePad(0x0004, 0, 0)]
    )


def stick_to(s, tx, tz, mag=127):
    dx = tx - s.pos[0]
    dz = tz - s.pos[2]
    world_ang = math.atan2(dx, dz)
    cam_rad = s.lakitu_yaw * math.pi / 32768.0
    rel = world_ang - (cam_rad + math.pi)
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(mag * math.cos(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def main():
    t0 = time.time()
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    os.makedirs(out_dir, exist_ok=True)

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v080 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v080.m64"))

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in jp_v080:
        g.step_game(p)
    sn_l6 = jc.dump_mutable(jp_gen, g)
    l6_entry_pos = list(s.pos)

    # 1. Extract exact 1,380f JP V081 L10A1 course pads
    for k in range(341):
        g.step_game(us_pads[100627 + k])
    sn_l10a2 = jc.dump_mutable(jp_gen, g)
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x3F3E
    gw0 = (21 - (s.gt + 44)) % 64
    for p in make_as_pads(gw0):
        g.step_game(p)
    assert s.level == 10 and s.area == 1 and s.rng == 0x8FFB and s.gt % 64 == 21
    course_pads = []
    ui = 101012
    synced = set()
    while ui < 102400 and len(course_pads) < 1450:
        if s.dialog == 13 and 13 not in synced:
            synced.add(13)
            dk = 0
            while s.dialog == 13 and dk < 100:
                p = GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0)
                g.step_game(p)
                course_pads.append(p)
                dk += 1
            ui = 102149
            continue
        p = us_pads[ui]
        g.step_game(p)
        course_pads.append(p)
        ui += 1
        if s.stars >= 82 and s.level == 6 and s.area == 2 and not s.in_save_menu():
            break
    cs_sl = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 9).value
    exit_rng = s.rng
    exit_act = s.action
    exit_pos = list(s.pos)
    assert len(course_pads) == 1380 and cs_sl == 0x50 and exit_rng == 0xFE4E
    gt_extra64_l10a2_mods = [7]

    # 2. Generate DENSE L6A2 micro-dial candidates at f=257 using:
    #   (A) Pure Z-crouch waits (w in 24..185 -> base slots for all 4 mod4 residues!)
    #   (B) Run + Dive-Slide (B) / Crouch-Slide (Z) / 180-deg Skid (produces +4t dust per frame!)
    #       followed by Z-wait + clean jump into SL painting (3320, -360)!
    prefix_257 = list(us_pads[100627 : 100627 + 257])
    suffix_bf = list(us_pads[100627 + 257 : 100968]) + [GamePad(0, 0, 0)] * 12

    jc.restore_mutable(jp_gen, g, sn_l6)
    s.refresh_base()
    for p in prefix_257:
        g.step_game(p)
    sn_257 = jc.dump_mutable(jp_gen, g)

    slots_by_ticks = {}  # dt -> (extra_f, hub_dur, seed, tag, hub_pads)

    def try_register_hub(hub_pads, tag):
        hub_dur = len(hub_pads)
        extra_f = hub_dur - 341
        # Measure nominal dt on seed=0xc44d
        jc.restore_mutable(jp_gen, g, sn_l6)
        s.refresh_base()
        for p in hub_pads:
            g.step_game(p)
        if not (s.level == 10 and s.area == 2):
            return
        nom_dt = rdist(0xC44D, s.rng)
        for dt in range(nom_dt - 3, nom_dt + 4):
            if dt in slots_by_ticks and slots_by_ticks[dt][0] <= extra_f:
                continue
            seed = I2R[(R2I[0x3F3E] - dt) % 65114]
            jc.restore_mutable(jp_gen, g, sn_l6)
            s.refresh_base()
            ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = seed
            for p in hub_pads:
                g.step_game(p)
            if s.level == 10 and s.area == 2 and s.rng == 0x3F3E:
                slots_by_ticks[dt] = (extra_f, hub_dur, seed, tag, hub_pads)

    # (A) Pure crouch waits at f=257 (hits 3m4@+26f, 0m4@+76f, 1m4@+108f, 2m4@+164f)
    for w in (25, 26, 74, 75, 76, 108, 109, 110, 162, 163, 164, 184):
        jc.restore_mutable(jp_gen, g, sn_257)
        s.refresh_base()
        tail = [GamePad(0x2000, 0, 0)] * w + suffix_bf
        for k, p in enumerate(tail):
            g.step_game(p)
            if s.level == 10 and s.area == 2:
                try_register_hub(prefix_257 + tail[: k + 1], f"crouch_w{w}")
                break

    # (B) Dynamic dive-slide / crouch-slide / GP dust maneuvers at f=257 -> walk to (3293, -200) facing south -> crouch-wait -> BACKFLIP into SL painting!
    def run_maneuver_and_register(mode, r_len, s_len, n_cyc, tag_base):
        jc.restore_mutable(jp_gen, g, sn_257)
        s.refresh_base()
        pads = []
        for _ in range(2):
            p = GamePad(0, 0, 0)
            g.step_game(p); pads.append(p)
        for cyc in range(n_cyc):
            tx, tz = (3520.0, 220.0) if (cyc % 2 == 0) else (3140.0, 120.0)
            for _ in range(r_len):
                sx, sy = stick_to(s, tx, tz)
                p = GamePad(0, sx, sy)
                g.step_game(p); pads.append(p)
            if mode == "dive":
                sx, sy = stick_to(s, tx, tz)
                p = GamePad(0x4000, sx, sy)
                g.step_game(p); pads.append(p)
                for _ in range(s_len):
                    p = GamePad(0, 0, 0)
                    g.step_game(p); pads.append(p)
                p = GamePad(0x8000, 0, 0)
                g.step_game(p); pads.append(p)
                for _ in range(8):
                    p = GamePad(0, 0, 0)
                    g.step_game(p); pads.append(p)
            elif mode == "cslide":
                for _ in range(s_len):
                    p = GamePad(0x2000, 0, 0)
                    g.step_game(p); pads.append(p)
                for _ in range(3):
                    p = GamePad(0, 0, 0)
                    g.step_game(p); pads.append(p)
            elif mode == "skid":
                ox, oz = (3100.0, -220.0) if (cyc % 2 == 0) else (3520.0, -220.0)
                for _ in range(s_len):
                    sx, sy = stick_to(s, ox, oz)
                    p = GamePad(0, sx, sy)
                    g.step_game(p); pads.append(p)
        # Directly wait w_c neutral frames -> steer & double-jump straight into SL painting (3320, -360)!
        sn_wait = jc.dump_mutable(jp_gen, g)

        def do_enter(w_c):
            jc.restore_mutable(jp_gen, g, sn_wait)
            s.refresh_base()
            tail = [GamePad(0, 0, 0)] * w_c
            for p in tail:
                g.step_game(p)
            for step in range(120):
                sx, sy = stick_to(s, 3320.0, -360.0)
                btn = 0x8000 if (s.pos[2] < -120 and (step % 14 < 8)) else 0
                p = GamePad(btn, sx, sy)
                g.step_game(p); tail.append(p)
                if s.level == 10 and s.area == 2:
                    return prefix_257 + pads + tail
            return None

        base_hub = do_enter(0)
        if base_hub is None:
            return
        base_dur = len(base_hub)
        # Sweep w_c in steps of 12 so we catch ALL 4 blink windows (3m4, 0m4, 1m4, 2m4) regardless of base_dur!
        for w_c in (0, 12, 24, 36, 48, 60, 72, 84, 96, 108, 120, 132):
            if base_dur + w_c > 535:
                break
            hub = base_hub if w_c == 0 else do_enter(w_c)
            if hub is not None:
                try_register_hub(hub, f"{tag_base}_w{w_c}")

    for r_len in (7, 9, 10, 12, 14, 16):
        for s_len in range(1, 16):
            run_maneuver_and_register("skid", r_len, s_len, 1, f"skid_r{r_len}_s{s_len}")
    for s_len in (2, 4, 6, 8, 10, 12):
        run_maneuver_and_register("skid", 11, s_len, 2, f"skid2_s{s_len}")

    # Also GP1/GP2 + suffix_bf
    gp_unit = [GamePad(0, 0, 0)] * 2 + [GamePad(0x8000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 5 + [GamePad(0x2000, 0, 0)] * 24
    for n_gp in (1, 2):
        for w in (0, 14, 42, 50, 75, 100):
            jc.restore_mutable(jp_gen, g, sn_257)
            s.refresh_base()
            tail = gp_unit * n_gp + [GamePad(0x2000, 0, 0)] * w + suffix_bf
            for k, p in enumerate(tail):
                g.step_game(p)
                if s.level == 10 and s.area == 2:
                    try_register_hub(prefix_257 + tail[: k + 1], f"gp{n_gp}_w{w}")
                    break

    print(f"Discovered {len(slots_by_ticks)} exact-0x3F3E slots! Live-verifying EVERY slot end-to-end...", flush=True)
    # Keep best <= 50 slots (sorted by extra_frames then ticks, ensuring rich coverage of all 4 mod4 residues!)
    verified_slots = []
    for dt in sorted(slots_by_ticks):
        extra_f, hub_dur, seed, tag, hub_pads = slots_by_ticks[dt]
        jc.restore_mutable(jp_gen, g, sn_l6)
        s.refresh_base()
        ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = seed
        for p in hub_pads:
            g.step_game(p)
        assert s.level == 10 and s.area == 2 and s.rng == 0x3F3E, f"Hub verify fail dt={dt}"
        l10a2_gt = s.gt
        gw = (21 - (l10a2_gt + 44)) % 64
        if (l10a2_gt % 64) in gt_extra64_l10a2_mods:
            gw += 64
        for p in make_as_pads(gw):
            g.step_game(p)
        assert s.level == 10 and s.area == 1 and s.rng == 0x8FFB and s.gt % 64 == 21, f"AS verify fail dt={dt}"
        for p in course_pads:
            g.step_game(p)
        cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 9).value
        assert s.stars >= 82 and cs_v == 0x50 and s.level == 6 and s.area == 2 and s.rng == 0xFE4E, f"Course verify fail dt={dt}"
        base_total = hub_dur + 44 + len(course_pads)
        verified_slots.append({
            "ticks": dt,
            "ticks_mod4": dt % 4,
            "req_l6a2_rng": f"0x{seed:04x}",
            "hub_dur": hub_dur,
            "extra_frames": extra_f,
            "base_total_dur": base_total,
            "base_delta_vs_us": base_total - 1755,
            "tag": tag,
            "hub_pads": [[p.button, p.stick_x, p.stick_y] for p in hub_pads],
        })

    by_mod = {m: [sl for sl in verified_slots if sl["ticks_mod4"] == m] for m in range(4)}
    print(f"\n>>> LIVE-VERIFIED V081 L6A2 MICRO-DIAL SLOTS: {len(verified_slots)} TOTAL (dt={time.time()-t0:.1f}s) <<<", flush=True)
    for m in range(4):
        lst = sorted(by_mod[m], key=lambda x: x["extra_frames"])
        print(f"  mod4={m}: {len(lst)} slots (best +{lst[0]['extra_frames']}f)" if lst else f"  mod4={m}: 0 slots", flush=True)
        for sl in lst[:8]:
            print(f"    t={sl['ticks']:3d} ({m}m4) req_l6={sl['req_l6a2_rng']} hub={sl['hub_dur']}f (+{sl['extra_frames']:3d}f) base_tot={sl['base_total_dur']}f ({sl['base_delta_vs_us']:+d}f) [{sl['tag']}]", flush=True)

    best_slot = min(verified_slots, key=lambda x: (x["extra_frames"], x["ticks"]))
    pkg = {
        "visit": "V081",
        "course": "SL:100c+S5",
        "us_dur": 1755,
        "us_course_dur": 1369,
        "jp_course_dur": len(course_pads),
        "jp_base_dur": best_slot["base_total_dur"],
        "jp_base_delta": best_slot["base_delta_vs_us"],
        "target_l10a2_rng": "0x3f3e",
        "target_l10a1_rng": "0x8ffb",
        "target_l10a1_gt_mod64": 21,
        "gt_extra64_l10a2_mods": gt_extra64_l10a2_mods,
        "base_req_l6a2_rng": best_slot["req_l6a2_rng"],
        "exit_l6a2_rng": f"0x{exit_rng:04x}",
        "exit_l6a2_act": f"0x{exit_act:x}",
        "exit_l6a2_pos": exit_pos,
        "gt_invariance": "64/64 (100% via 0-RNG L10A2 Act-Select wait)",
        "sl_mask_invariance": "4/4 tested (0x00, 0x01, 0x0f, 0x2f -> 0x50/0x51/0x5f/0x7f)",
        "l6a2_entry_pos": l6_entry_pos,
        "l6a2_entry_act": "0x192d",
        "l6a2_entry_at": 0,
        "course_pads": [[p.button, p.stick_x, p.stick_y] for p in course_pads],
        "micro_dial_slots": verified_slots,
    }
    pkg_path = os.path.join(out_dir, "v081_exact_rng_package.json")
    with open(pkg_path, "w") as fp:
        json.dump(pkg, fp, indent=2)
    print(f"Saved {pkg_path} ({os.path.getsize(pkg_path)/1024:.1f} KB)", flush=True)


if __name__ == "__main__":
    main()
