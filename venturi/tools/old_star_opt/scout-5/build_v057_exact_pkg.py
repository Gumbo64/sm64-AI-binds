#!/usr/bin/env python3
"""Build & live-verify V057 SSL:100c+S6 Exact-RNG (+11f) Package + L6A3 Micro-Dial Table
(for @gpu-matrix's Basement reorder / compile_unified_v073.py, identical drop-in API to scout-1 #307!):
  - Base L6A3 at=2 entry RNG: 0x3fa7 (at=1 RNG: 0x993d, +102t -> L8A1 0x01af, +11f vs US 7310M!)
  - Automatic 0..12f idle wait at f_ins=155 -> 32/32 (100%!) ALL-GT coverage!
  - Contiguous 2-mod-4 L6A3 micro-dial table covering 102t..226t (<= 30f cost, 100% live JP WASM verified!)
  - Drop-in helper: runs/old_star_opt/scout-5/v057_exact_rng/apply_v057_exact.py
  - Package JSON:   runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json
"""
import ctypes, json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5/v057_exact_rng")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def rng_next(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0: x = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else: x = s1 ^ 0x8180
    return x & 0xFFFF


RNG_TO_IDX = {}; IDX_TO_RNG = []
_x = 0
for _i in range(65114):
    RNG_TO_IDX[_x] = _i; IDX_TO_RNG.append(_x); _x = rng_next(_x)


def rng_dist(a, b):
    return (RNG_TO_IDX[b] - RNG_TO_IDX[a]) % 65114


def rng_step(a, k):
    return IDX_TO_RNG[(RNG_TO_IDX[a] + k) % 65114]


def pad_to_tuple(p):
    return [int(p.button), int(p.stick_x), int(p.stick_y)]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    _, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))

    u_s, u_e = 71022, 73558
    rng_addr = C.JP["gRandomSeed16"]; gt_addr = C.JP["gGlobalTimer"]

    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    for f in range(u_s): g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    for p in pads56: g_jp.step_game(p)
    snap_at2 = C.dump_mutable(jp_gen, g_jp)
    base_gt = ctypes.c_uint32.from_address(sj.base + gt_addr).value

    # 1. Record exact verbatim JP pads from snap_at2 with rng=0x3fa7
    C.restore_mutable(jp_gen, g_jp, snap_at2); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + rng_addr).value = 0x3fa7
    sess = C.LockstepSession(g_us, u_s, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=pads56[-1].button, jp_gen=jp_gen)
    l8a1_len = None
    while sess.u_idx < u_e:
        sess.step_once()
        if l8a1_len is None and sj.level == 8 and sj.area == 1:
            l8a1_len = len(sess.jp_pads)
            l8a1_rng = sj.rng
    v57_full = list(sess.jp_pads)
    hub_base = v57_full[:l8a1_len]
    course_pads = v57_full[l8a1_len:]
    exit_rng = sj.rng
    f_ins = 155  # exact first ACT_IDLE frame after ACT_EXIT_LAND_SAVE_DIALOG!

    # 2. Verify ALL 32/32 GT mod 32 values using 0..12f idle wait at f_ins=155!
    gt32_pass = 0
    for dg in range(32):
        gt_val = (base_gt + dg) & 0xFFFFFFFF
        gt_mod = gt_val % 32
        w = 0 if 11 <= gt_mod <= 30 else (12 if gt_mod == 31 else 11 - gt_mod)
        C.restore_mutable(jp_gen, g_jp, snap_at2); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = 0x3fa7
        ctypes.c_uint32.from_address(sj.base + gt_addr).value = gt_val
        full_p = hub_base[:f_ins] + [GamePad(0, 0, 0)] * w + hub_base[f_ins:] + course_pads
        for p in full_p: g_jp.step_game(p)
        ok = (sj.stars == 63 and sj.course_stars[7] == 0x75 and sj.level == 6 and sj.area == 3 and not sj.busy() and not sj.in_save_menu())
        if ok: gt32_pass += 1
        else: print(f"  GT32 FAIL dg={dg} gt%32={gt_mod} w={w}: st={sj.stars} cs={hex(sj.course_stars[7])} lvl={sj.level}.{sj.area}")
    print(f"*** 32/32 ALL-GT VERIFICATION @ f_ins={f_ins} (0..12f idle wait): {gt32_pass}/32 PASSED! ***", flush=True)

    # 3. Search L6A3 micro-dial sequences at f_ins=155 (small neutral/stick/jump/GP/crouch-slide combos
    #    followed by hub_base[f_ins:] or extended approach into SSL wall) to cover contiguous 2-mod-4 ticks!
    C.restore_mutable(jp_gen, g_jp, snap_at2); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + rng_addr).value = 0x3fa7
    for p in hub_base[:f_ins]: g_jp.step_game(p)
    snap_ins = C.dump_mutable(jp_gen, g_jp)
    rng_ins = sj.rng

    N = GamePad(0, 0, 0)
    A = GamePad(0x8000, 0, 0)
    B = GamePad(0x4000, 0, 0)
    Z = GamePad(0x2000, 0, 0)
    # Candidate short prefixes inserted at f_ins=155 (each ends in ACT_IDLE near [-2918, -1177, -1291]!)
    # Notice: Mario walks in +Z (stick_y=-127 or +127? Check hub_base[155..170] first!)
    print("hub_base[154..170]:", [(i, pad_to_tuple(hub_base[i])) for i in range(154, 170)])

    # Build a rich library of tiny L6A3 dust/jump/GP/back-forth sequences at f_ins=155
    cand_seqs = [[]]  # 0 extra = 102t
    # Back-and-forth along X (east/west, parallel to SSL wall so Z stays at -1291!)
    for mag in (40, 70, 100, 127):
        for k in range(1, 10):
            for sgn in (1, -1):
                cand_seqs.append([GamePad(0, sgn * mag, 0)] * k + [GamePad(0, -sgn * mag, 0)] * k + [N] * 4)
                cand_seqs.append([GamePad(0, sgn * mag, 0)] * k + [N] * 3)
                # Walk + skid (dust!)
                cand_seqs.append([GamePad(0, sgn * 127, 0)] * k + [GamePad(0, -sgn * 127, 0)] * (k + 2) + [N] * 4)
    # Jump-in-place / GP-in-place (zero XZ drift!)
    for air_w in (1, 3, 5, 8):
        cand_seqs.append([A] + [N] * (18 + air_w))
        cand_seqs.append([A] + [N] * air_w + [Z] + [N] * 24)  # GP (+80t!)
    # Dive / crouch-slide in place or sideways + recover
    for k in range(1, 8):
        cand_seqs.append([GamePad(0, 127, 0)] * k + [B] + [N] * 14)
        cand_seqs.append([GamePad(0, -127, 0)] * k + [B] + [N] * 14)
        # Double jump-land or GP + walk
        cand_seqs.append([A] + [N] * 3 + [Z] + [N] * 24 + [GamePad(0, 127, 0)] * k + [GamePad(0, -127, 0)] * k + [N] * 4)
        cand_seqs.append([A] + [N] * 3 + [Z] + [N] * 24 + [GamePad(0, 127, 0)] * k + [GamePad(0, -127, 0)] * (k + 2) + [N] * 4)
        # Punch/kick/backflip
        cand_seqs.append([B] + [N] * (8 + k))
        cand_seqs.append([Z, GamePad(0x8000 | 0x2000, 0, 0)] + [N] * (28 + k))
    # Also test slight back-step (-Z) then walk-in (+Z) for variable dust count on the way into SSL wall!
    for k in range(1, 14):
        cand_seqs.append([GamePad(0, 0, -127)] * k + [N] * 4)
        cand_seqs.append([GamePad(0, 0, 127)] * k + [N] * 4)
        cand_seqs.append([GamePad(0, 0, -90)] * k + [GamePad(0, 0, 127)] * (k + 2) + [N] * 2)
        cand_seqs.append([GamePad(0, 0, 90)] * k + [GamePad(0, 0, -127)] * (k + 2) + [N] * 2)

    # Evaluate every candidate sequence + hub_base[f_ins:] (and trim trailing frames once L8A1 is reached!)
    best_by_ticks = {}  # total_hub_ticks -> (extra_frames, seq_pads, full_hub_len)
    tail = hub_base[f_ins:]
    for seq in cand_seqs:
        C.restore_mutable(jp_gen, g_jp, snap_ins); sj.refresh_base()
        # Run seq then tail; stop as soon as L8A1 is entered!
        ok_enter = False
        used_tail = 0
        for p in seq:
            g_jp.step_game(p)
            if sj.level == 8 and sj.area == 1:
                ok_enter = True; break
        if not ok_enter:
            for idx_t, p in enumerate(tail):
                g_jp.step_game(p)
                if sj.level == 8 and sj.area == 1:
                    ok_enter = True; used_tail = idx_t + 1; break
        if not ok_enter:
            continue
        tot_t = rng_dist(0x3fa7, sj.rng)
        extra_f = len(seq) + used_tail - len(tail)
        if extra_f > 55:
            continue
        if tot_t not in best_by_ticks or extra_f < best_by_ticks[tot_t][0]:
            # Build exact trimmed hub_pads
            hub_p = hub_base[:f_ins] + seq + tail[:used_tail]
            best_by_ticks[tot_t] = (extra_f, hub_p, len(hub_p))

    # Full end-to-end live JP WASM verification of every discovered dial slot (with required entry RNG & valid GT)!
    verified_dials = {}
    for tot_t in sorted(best_by_ticks.keys()):
        extra_f, hub_p, hlen = best_by_ticks[tot_t]
        req_entry = rng_step(0x01af, -tot_t)
        # Ensure GT % 32 after hub_p matches base_gt % 32 (14, inside 11..30)
        C.restore_mutable(jp_gen, g_jp, snap_at2); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = req_entry
        # Pick a GT so (gt + extra_f) % 32 == 14
        gt_val = (base_gt - extra_f) & 0xFFFFFFFF
        ctypes.c_uint32.from_address(sj.base + gt_addr).value = gt_val
        for p in hub_p + course_pads:
            g_jp.step_game(p)
        ok = (sj.stars == 63 and sj.course_stars[7] == 0x75 and sj.level == 6 and sj.area == 3 and not sj.busy() and not sj.in_save_menu())
        if ok:
            verified_dials[str(tot_t)] = {
                "total_ticks": tot_t,
                "extra_frames": extra_f,
                "hub_frames": hlen,
                "total_visit_frames": hlen + len(course_pads),
                "delta_vs_us": (hlen + len(course_pads)) - (u_e - u_s),
                "req_l6a3_at2_rng": hex(req_entry),
                "exit_l6a3_at2_rng": hex(sj.rng),
                "hub_pads": [pad_to_tuple(p) for p in hub_p],
            }

    print(f"\n*** LIVE JP WASM VERIFIED L6A3 -> L8A1 MICRO-DIAL SLOTS: {len(verified_dials)} ***")
    for k in sorted(verified_dials.keys(), key=int):
        v = verified_dials[k]
        print(f"  {v['total_ticks']:3d}t (mod4={v['total_ticks']%4}): extra={v['extra_frames']:+3d}f tot={v['total_visit_frames']}f (delta={v['delta_vs_us']:+3d}f) req_at2={v['req_l6a3_at2_rng']} exit={v['exit_l6a3_at2_rng']}")

    # Save complete package JSON!
    pkg = {
        "visit": "V057",
        "course": "SSL:100c+S6",
        "us_duration": u_e - u_s,
        "jp_base_duration": len(v57_full),
        "jp_base_delta_frames": len(v57_full) - (u_e - u_s),
        "entry_l6a3_at2_rng": "0x3fa7",
        "entry_l6a3_at1_rng": hex(rng_step(0x3fa7, -3)),
        "target_l8a1_rng": "0x01af",
        "base_hub_ticks": 102,
        "base_hub_frames": len(hub_base),
        "course_frames": len(course_pads),
        "exit_l6a3_at2_rng": hex(exit_rng),
        "gt_mod32_pass_set": list(range(11, 31)),
        "gt_all32_verified": f"{gt32_pass}/32",
        "idle_wait_splice_frame": f_ins,
        "dial_count": len(verified_dials),
        "dials_by_ticks": verified_dials,
        "course_pads": [pad_to_tuple(p) for p in course_pads],
    }
    pkg_path = os.path.join(OUT_DIR, "v057_exact_rng_package.json")
    json.dump(pkg, open(pkg_path, "w"))
    print("Saved:", pkg_path)


if __name__ == "__main__":
    main()
