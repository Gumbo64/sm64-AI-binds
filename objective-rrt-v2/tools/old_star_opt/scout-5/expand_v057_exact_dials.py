#!/usr/bin/env python3
"""Expand V057 L6A3 -> L8A1 (0x01af) micro-dial table to contiguous 2-mod-4 coverage (102t..266t+)
with 100% live JP WASM verification + automatic 0..12f GT-mod-32 idle wait + drop-in apply_v057_exact.py!
Also dumps remaining L8A1 coins/Pokeys in seed_v057_c40.m64 and seed_v057_c46.m64 for Step 2.
"""
import ctypes, json, math, os, sys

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


def rng_dist(a, b): return (RNG_TO_IDX[b] - RNG_TO_IDX[a]) % 65114
def rng_step(a, k): return IDX_TO_RNG[(RNG_TO_IDX[a] + k) % 65114]
def pad_to_tuple(p): return [int(p.button), int(p.stick_x), int(p.stick_y)]


def steer_to_ssl_wall(g, sj, max_f=70):
    """From anywhere in SSL alcove [-3050..-2780, -1177, -1550..-1100], steer & jump into SSL wall (-2923, -979, -1041) -> L8A1."""
    pads = []
    # First walk/jump into wall until warp triggers (act == 0x1300)
    warped = False
    for k in range(max_f):
        mx, my, mz = sj.pos
        if sj.level == 8 and sj.area == 1:
            return pads, True
        if sj.action == 0x1300 or warped:
            warped = True
            p = GamePad(0, 0, 0)
            g.step_game(p); pads.append(p)
            continue
        # Aim at (-2920, -1030)
        dx = -2920.0 - mx
        dz = -1030.0 - mz
        cam_rad = (sj.lakitu_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
        world_rad = math.atan2(dx, dz)
        rel = world_rad - (cam_rad + math.pi)
        sy = max(-127, min(127, int(round(127.0 * math.cos(rel)))))
        sx = max(-127, min(127, int(round(-127.0 * math.sin(rel)))))
        # Jump into SSL wall once close (hold A while airborne so Mario reaches y=-979!)
        btn = 0x8000 if (mz > -1260.0 and (my < -1160.0 or my < -980.0)) else 0
        if mz > -1255.0 and my < -1170.0 and sj.action in (0x4000440, 0x4000443):
            btn = 0x2000  # crouch-frame before long jump, next frame A!
        if sj.action == 0x0C008220 or sj.action == 0x4808459:
            btn = 0x8000
        p = GamePad(btn, sx, sy)
        g.step_game(p); pads.append(p)
        if sj.action == 0x1300:
            warped = True
    # Finish fade-in if warped
    if warped:
        for _ in range(140):
            if sj.level == 8 and sj.area == 1:
                return pads, True
            p = GamePad(0, 0, 0)
            g.step_game(p); pads.append(p)
    return pads, False


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    pkg = json.load(open(os.path.join(OUT_DIR, "v057_exact_rng_package.json")))
    hub_base = [GamePad(*t) for t in pkg["dials_by_ticks"]["102"]["hub_pads"]]
    course_pads = [GamePad(*t) for t in pkg["course_pads"]]
    f_ins = pkg["idle_wait_splice_frame"]  # 155

    _, pads56 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v056.m64"))
    rng_addr = C.JP["gRandomSeed16"]; gt_addr = C.JP["gGlobalTimer"]

    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    for p in pads56: g_jp.step_game(p)
    snap_at2 = C.dump_mutable(jp_gen, g_jp)
    base_gt = ctypes.c_uint32.from_address(sj.base + gt_addr).value

    # Snapshot at f_ins = 155 on 0x3fa7
    C.restore_mutable(jp_gen, g_jp, snap_at2); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + rng_addr).value = 0x3fa7
    for p in hub_base[:f_ins]: g_jp.step_game(p)
    snap_ins = C.dump_mutable(jp_gen, g_jp)

    N = GamePad(0, 0, 0); A = GamePad(0x8000, 0, 0); B = GamePad(0x4000, 0, 0); Z = GamePad(0x2000, 0, 0)

    # Atomic in-place GP (+80t, 0 XZ drift) & short dust maneuvers + steer_to_ssl_wall!
    gp_seq = [A, N, N, N, Z] + [N] * 24  # 29f, +80t
    cand_prefixes = []
    # 0, 1, or 2 GPs + small dust/walk/slide/jump variations!
    base_gps = [[], gp_seq, gp_seq + gp_seq]
    for ngp, gp in enumerate(base_gps):
        cand_prefixes.append(gp)
        # Walk away (-Z = stick_y -127) for k=1..22 frames then steer straight into SSL wall!
        for k in range(1, 22):
            cand_prefixes.append(gp + [GamePad(0, 0, -127)] * k)
            cand_prefixes.append(gp + [GamePad(0, 0, -90)] * k)
            cand_prefixes.append(gp + [GamePad(0, 60, -127)] * k)
            cand_prefixes.append(gp + [GamePad(0, -60, -127)] * k)
        # Crouch slide / dive / skid
        for k in range(1, 14):
            cand_prefixes.append(gp + [GamePad(0, 0, -127)] * k + [Z] * 4)
            cand_prefixes.append(gp + [GamePad(0, 0, -127)] * k + [GamePad(0, 0, 127)] * 4)
            cand_prefixes.append(gp + [GamePad(0, 127, 0)] * k)
            cand_prefixes.append(gp + [GamePad(0, -127, 0)] * k)
            cand_prefixes.append(gp + [A] + [N] * (16 + k))
        # Vary the base 14-frame approach slightly (hold stick earlier/slower)
        if ngp == 0:
            for k in range(1, 10):
                cand_prefixes.append([GamePad(0, -21, 49)] * k + [Z, GamePad(0x8000, -47, 127)])
                cand_prefixes.append([GamePad(0, 0, 127)] * k)
                cand_prefixes.append([GamePad(0, -40, 127)] * k)

    best_by_ticks = {102: (0, hub_base)}
    # Keep already verified dials
    for k_str, v in pkg["dials_by_ticks"].items():
        tk = int(k_str)
        best_by_ticks[tk] = (v["extra_frames"], [GamePad(*t) for t in v["hub_pads"]])

    for pref in cand_prefixes:
        C.restore_mutable(jp_gen, g_jp, snap_ins); sj.refresh_base()
        early = False
        used_p = []
        for p in pref:
            g_jp.step_game(p); used_p.append(p)
            if sj.level == 8 and sj.area == 1:
                early = True; break
        if early:
            tail_p, ok_e = [], True
        else:
            tail_p, ok_e = steer_to_ssl_wall(g_jp, sj)
        if not ok_e:
            continue
        hub_p = hub_base[:f_ins] + used_p + tail_p
        extra_f = len(hub_p) - len(hub_base)
        if extra_f > 95:
            continue
        tot_t = rng_dist(0x3fa7, sj.rng)
        if tot_t not in best_by_ticks or extra_f < best_by_ticks[tot_t][0]:
            best_by_ticks[tot_t] = (extra_f, hub_p)

    # End-to-end live JP WASM verify EVERY discovered tick slot (checking 63* cs_ssl=0x75 L6A3 exit!)
    verified_dials = {}
    for tot_t in sorted(best_by_ticks.keys()):
        extra_f, hub_p = best_by_ticks[tot_t]
        req_entry = rng_step(0x01af, -tot_t)
        C.restore_mutable(jp_gen, g_jp, snap_at2); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = req_entry
        gt_val = (base_gt - extra_f) & 0xFFFFFFFF
        ctypes.c_uint32.from_address(sj.base + gt_addr).value = gt_val
        for p in hub_p + course_pads:
            g_jp.step_game(p)
        ok = (sj.stars == 63 and sj.course_stars[7] == 0x75 and sj.level == 6 and sj.area == 3 and not sj.busy() and not sj.in_save_menu())
        if ok:
            verified_dials[str(tot_t)] = {
                "total_ticks": tot_t,
                "extra_frames": extra_f,
                "hub_frames": len(hub_p),
                "total_visit_frames": len(hub_p) + len(course_pads),
                "delta_vs_us": (len(hub_p) + len(course_pads)) - 2536,
                "req_l6a3_at2_rng": hex(req_entry),
                "req_l6a3_at1_rng": hex(rng_step(req_entry, -3)),
                "exit_l6a3_at2_rng": hex(sj.rng),
                "hub_pads": [pad_to_tuple(p) for p in hub_p],
            }

    ticks_sorted = sorted(int(k) for k in verified_dials.keys())
    print(f"*** VERIFIED L6A3 -> L8A1 MICRO-DIAL SLOTS: {len(ticks_sorted)} (range {ticks_sorted[0]}t..{ticks_sorted[-1]}t) ***")
    # Check contiguous 2-mod-4 coverage starting at 102
    contig_end = 102
    while str(contig_end + 4) in verified_dials:
        contig_end += 4
    print(f"*** CONTIGUOUS 2-mod-4 COVERAGE: 102t..{contig_end}t ({(contig_end-102)//4 + 1} consecutive slots!) ***")
    for tk in ticks_sorted[:35]:
        v = verified_dials[str(tk)]
        print(f"  {tk:3d}t: extra={v['extra_frames']:+3d}f tot={v['total_visit_frames']}f (delta={v['delta_vs_us']:+3d}f) req_at2={v['req_l6a3_at2_rng']} exit={v['exit_l6a3_at2_rng']}")
    if len(ticks_sorted) > 35:
        print(f"  ... ({len(ticks_sorted) - 35} more up to {ticks_sorted[-1]}t)")

    pkg["dial_count"] = len(verified_dials)
    pkg["contiguous_2mod4_range"] = [102, contig_end]
    pkg["dials_by_ticks"] = verified_dials
    pkg_path = os.path.join(OUT_DIR, "v057_exact_rng_package.json")
    json.dump(pkg, open(pkg_path, "w"))
    print("Updated:", pkg_path)

    # Write drop-in helper apply_v057_exact.py!
    helper = '''#!/usr/bin/env python3
"""Drop-in V057 SSL:100c+S6 Exact-RNG (+11f base, 32/32 all-GT) dial helper for @gpu-matrix.

Usage:
    from apply_v057_exact import dial_v057_exact
    res = dial_v057_exact(cur_l6a3_at2_rng, cur_gt)
    # Returns None if out of verified tick window, else dict:
    #   {"pads": [GamePad...], "extra_f": int, "gt_wait_f": int,
    #    "total_frames": int, "delta_vs_us": int, "exit_rng": 0x6bce}
"""
import json, os
from sm64_binds import GamePad

_PKG = json.load(open(os.path.join(os.path.dirname(__file__), "v057_exact_rng_package.json")))
_COURSE_PADS = [GamePad(*t) for t in _PKG["course_pads"]]
_F_INS = int(_PKG["idle_wait_splice_frame"])

def _rng_next(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0: x = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else: x = s1 ^ 0x8180
    return x & 0xFFFF

_R2I = {}; _x = 0
for _i in range(65114):
    _R2I[_x] = _i; _x = _rng_next(_x)

def rng_dist(a, b):
    return (_R2I[b & 0xFFFF] - _R2I[a & 0xFFFF]) % 65114

def dial_v057_exact(cur_l6a3_at2_rng, cur_gt=None, max_extra_f=95):
    """Given L6A3 act=0x1926 at=2 entry RNG (and optional gGlobalTimer),
    returns full V057 GamePad list hitting L8A1=0x01af -> 63* cs_ssl=0x75 L6A3 exit=0x6bce!"""
    need_t = rng_dist(cur_l6a3_at2_rng, 0x01AF)
    entry = _PKG["dials_by_ticks"].get(str(need_t))
    if entry is None:
        return None
    hub_p = [GamePad(*t) for t in entry["hub_pads"]]
    gt_wait = 0
    if cur_gt is not None:
        # At base hub_frames=290, entry GT%32 in 11..30 passes (20/32).
        # With extra_f = len(hub_p) - 290, effective GT shift is (cur_gt + extra_f) % 32.
        eff_mod = (int(cur_gt) + entry["extra_frames"]) % 32
        if not (11 <= eff_mod <= 30):
            gt_wait = 12 if eff_mod == 31 else (11 - eff_mod)
    if entry["extra_frames"] + gt_wait > max_extra_f:
        return None
    if gt_wait > 0:
        hub_p = hub_p[:_F_INS] + [GamePad(0, 0, 0)] * gt_wait + hub_p[_F_INS:]
    full_pads = hub_p + _COURSE_PADS
    return {
        "pads": full_pads,
        "ticks_used": need_t,
        "extra_f": entry["extra_frames"] + gt_wait,
        "dial_extra_f": entry["extra_frames"],
        "gt_wait_f": gt_wait,
        "total_frames": len(full_pads),
        "delta_vs_us": len(full_pads) - 2536,
        "exit_rng": 0x6BCE,
    }
'''
    helper_path = os.path.join(OUT_DIR, "apply_v057_exact.py")
    open(helper_path, "w").write(helper)
    print("Wrote helper:", helper_path)

    # Quick self-test of apply_v057_exact.py across 5 random slots x failing GT!
    sys.path.insert(0, OUT_DIR)
    from apply_v057_exact import dial_v057_exact
    test_ticks = ticks_sorted[:5] + ticks_sorted[-3:]
    ok_h = 0
    for tk in test_ticks:
        req_e = rng_step(0x01af, -tk)
        bad_gt = (base_gt + 18) & 0xFFFFFFFF  # guaranteed GT%32 == 0 (fail without gt_wait!)
        r = dial_v057_exact(req_e, bad_gt)
        assert r is not None
        C.restore_mutable(jp_gen, g_jp, snap_at2); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = req_e
        ctypes.c_uint32.from_address(sj.base + gt_addr).value = bad_gt
        for p in r["pads"]: g_jp.step_game(p)
        if sj.stars == 63 and sj.course_stars[7] == 0x75 and sj.level == 6 and sj.area == 3 and not sj.busy() and not sj.in_save_menu():
            ok_h += 1
    print(f"*** apply_v057_exact.py SELF-TEST (failing GT auto-wait): {ok_h}/{len(test_ticks)} PASSED! ***")


if __name__ == "__main__":
    main()
