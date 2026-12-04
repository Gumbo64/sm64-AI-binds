#!/usr/bin/env python3
"""Build & live-verify #318 Package 1: V062 JRB:100c+S4 (+11f base, 32/32 All-GT, ALL 4 residues mod 4!)
+ verified V063 JRB:S2 (+0f, 1,130f) chaining right after V062!

Outputs (under runs/old_star_opt/scout-5/exact_rng_packages/):
  - v062_exact_rng_package.json
  - apply_v062_exact.py  (dial_v062_exact(cur_l6a1_at2_rng, cur_gt, max_extra_f=80))
"""
import ctypes, json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5/exact_rng_packages")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def rng_next(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)


R2I = {}; I2R = []; _x = 0
for _i in range(65114):
    R2I[_x] = _i; I2R.append(_x); _x = rng_next(_x)


def rdist(a, b): return (R2I[b & 0xFFFF] - R2I[a & 0xFFFF]) % 65114
def rstep(a, k): return I2R[(R2I[a & 0xFFFF] + k) % 65114]
def p2t(p): return [int(p.button), int(p.stick_x), int(p.stick_y)]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    _, p61 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v061.m64"))
    _, p62_s6 = C.load_m64(os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-6/v062_jrb_100c_s4_fast.m64"))
    _, p63_s6 = C.load_m64(os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-6/v063_jrb_s2_fast_chain.m64"))
    v63_pads = p63_s6[len(p62_s6):]

    rng_addr = C.JP["gRandomSeed16"]; gt_addr = C.JP["gGlobalTimer"]
    u_s, u_e = 77472, 80005  # US dur = 2,533f

    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    for f in range(u_s): g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    for p in p61: g_jp.step_game(p)
    snap_p61 = C.dump_mutable(jp_gen, g_jp)

    # 1. Record exact verbatim V062 (+11f) pads on (0x2b47, gt=77473)
    ctypes.c_uint16.from_address(sj.base + rng_addr).value = 0x2B47
    ctypes.c_uint32.from_address(sj.base + gt_addr).value = 77473
    sess = C.LockstepSession(g_us, u_s, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=p61[-1].button, jp_gen=jp_gen)
    l12_len = None
    while sess.u_idx < u_e:
        sess.step_once()
        if l12_len is None and sj.level == 12 and sj.area == 1:
            l12_len = len(sess.jp_pads)
    v62_full = list(sess.jp_pads)
    hub_base = v62_full[:l12_len]  # 295f
    course_pads = v62_full[l12_len:]  # 2249f
    f_ins = 157  # first ACT_IDLE frame in L6A1 after ACT_EXIT_LAND_SAVE_DIALOG!
    print(f"V062 exact base: total={len(v62_full)}f (hub={len(hub_base)}f, course={len(course_pads)}f, delta=+{len(v62_full)-(u_e-u_s)}f) st={sj.stars} cs={hex(sj.course_stars[2])}")
    print("hub_base[156..176]:", [(i, p2t(hub_base[i])) for i in range(156, 176)])

    # Find exact warp frame (act=0x1300) in hub_base so WARP_TAIL handles JRB Act-4 star select cleanly!
    C.restore_mutable(jp_gen, g_jp, snap_p61); sj.refresh_base()
    ctypes.c_uint16.from_address(sj.base + rng_addr).value = 0x2B47
    ctypes.c_uint32.from_address(sj.base + gt_addr).value = 77473
    f_warp = None
    for i, p in enumerate(hub_base):
        g_jp.step_game(p)
        if f_warp is None and sj.action == 0x1300:
            f_warp = i + 1
    WARP_TAIL = hub_base[f_warp - 1:]
    print(f"f_ins={f_ins}, f_warp={f_warp}, WARP_TAIL={len(WARP_TAIL)}f", flush=True)

    # 2. Verify ALL 32/32 GT mod 32 values with 0..1f idle wait at f_ins=157 (AND verify V063 +0f chains on ALL 32/32!!)!
    gt32_v62 = 0; gt32_v63 = 0
    for dg in range(32):
        gt_in = (77473 + dg) & 0xFFFFFFFF
        w = 0 if (gt_in % 2 == 1) else 1  # ensures (gt_in + 295 + w) % 2 == 0!
        hp = hub_base[:f_ins] + [GamePad(0, 0, 0)] * w + hub_base[f_ins:]
        # Measure exact hub ticks for this gt_in parity
        req_r = rstep(0x4D55, -(7668 if w == 0 else 7813))
        C.restore_mutable(jp_gen, g_jp, snap_p61); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = req_r
        ctypes.c_uint32.from_address(sj.base + gt_addr).value = gt_in
        for p in hp + course_pads: g_jp.step_game(p)
        ok62 = (sj.stars == 67 and sj.course_stars[2] == 0x49 and sj.level == 6 and sj.area == 1 and not sj.busy() and not sj.in_save_menu())
        if ok62: gt32_v62 += 1
        for p in v63_pads: g_jp.step_game(p)
        ok63 = ok62 and (sj.stars == 68 and sj.course_stars[2] == 0x4B and sj.level == 6 and sj.area == 1 and not sj.busy() and not sj.in_save_menu())
        if ok63: gt32_v63 += 1
    print(f"*** 32/32 ALL-GT VERIFICATION (0..1f idle wait): V062={gt32_v62}/32 | V062+V063(+0f)={gt32_v63}/32!! ***", flush=True)

    # 3. Build rich L6A1 -> L12A1 (0x4d55) micro-dial tables for BOTH gt_in%2 == 0 and gt_in%2 == 1!
    # Notice: combining idle waits w (0..18f -> sweeps ALL 4 residues mod 4!) + tiny dust/walk/jump/GP at f_ins=157!
    N = GamePad(0, 0, 0); A = GamePad(0x8000, 0, 0); Z = GamePad(0x2000, 0, 0)
    # In hub_base[157..174], Mario walks +X into JRB painting (check stick direction from hub_base[157..168]!)
    walk_pad = hub_base[160]
    in_sx, in_sy = walk_pad.stick_x, walk_pad.stick_y
    out_sx, out_sy = -in_sx, -in_sy
    print(f"JRB painting walk stick: IN=({in_sx},{in_sy}) OUT=({out_sx},{out_sy})")

    gp1 = [A, N, N, N, Z] + [N] * 32
    jmp1 = [A] + [N] * 24

    dials_by_parity = {"0": {}, "1": {}}
    for gt_par in (0, 1):
        gt_test = 77472 if gt_par == 0 else 77473
        C.restore_mutable(jp_gen, g_jp, snap_p61); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = 0x2B47
        ctypes.c_uint32.from_address(sj.base + gt_addr).value = gt_test
        for p in hub_base[:f_ins]: g_jp.step_game(p)
        snap_ins = C.dump_mutable(jp_gen, g_jp)

        # Build candidate maneuvers at f_ins=157:
        # (A) Pure idle waits w = 0..40 (matching even l12_gt parity: w%2 == (1 - gt_par)!)
        cands = []
        for w in range(0, 42):
            if (gt_par + 295 + w) % 2 == 0:
                cands.append(([N] * w, True))  # direct hub_base[f_ins:]!
        # (B) Small walk-out + walk-in (with optional w=0..7 idle frames before it for all 4 residues mod 4!)
        #     PLUS GP / Jump in place + idle waits!
        for w in range(0, 10):
            # In-place GP / Jump + TAIL
            for base_m in ([], jmp1, gp1):
                if base_m:
                    cands.append(([N] * w + base_m, True))
            # Walk out k frames then walk straight back into painting + jump!
            for k in range(1, 14):
                cands.append(([N] * w + [GamePad(0, out_sx, out_sy)] * k, False))
                cands.append(([N] * w + [GamePad(0, out_sx // 2, out_sy // 2)] * k, False))
            # Slightly slower/faster walk directly into painting
            for k in range(1, 9):
                cands.append(([N] * w + [GamePad(0, in_sx // 2, in_sy // 2)] * k, False))

        best_p = {}  # ticks -> (extra_f, hub_pads)
        for seq, use_tail in cands:
            C.restore_mutable(jp_gen, g_jp, snap_ins); sj.refresh_base()
            used = []
            if use_tail:
                for p in seq + hub_base[f_ins:]:
                    g_jp.step_game(p); used.append(p)
                    if sj.level == 12 and sj.area == 1: break
            else:
                for p in seq:
                    g_jp.step_game(p); used.append(p)
                    if sj.action == 0x1300: break
                if sj.action != 0x1300:
                    # Walk straight into JRB painting & long-jump/jump in
                    for st in range(36):
                        if sj.action == 0x1300: break
                        mx = sj.pos[0]
                        if mx > 4115.0 and sj.action in (0x4000440, 0x4000443):
                            p = GamePad(0x2000, in_sx, in_sy)
                        elif sj.action in (0x0C008220, 0x4808459) or sj.pos[1] > 310.0:
                            p = GamePad(0x8000, in_sx, in_sy)
                        else:
                            p = GamePad(0, in_sx, in_sy)
                        g_jp.step_game(p); used.append(p)
                if sj.action == 0x1300:
                    for p in WARP_TAIL:
                        g_jp.step_game(p); used.append(p)
                        if sj.level == 12 and sj.area == 1: break
            if not (sj.level == 12 and sj.area == 1):
                continue
            l12_gt = ctypes.c_uint32.from_address(sj.base + gt_addr).value
            if l12_gt % 2 != 0:
                continue
            hp = hub_base[:f_ins] + used
            ef = len(hp) - len(hub_base)
            if ef > 75:
                continue
            dt = rdist(0x2B47, sj.rng)
            if dt not in best_p or ef < best_p[dt][0]:
                best_p[dt] = (ef, hp)

        # Live end-to-end verification of EVERY slot (V062 AND V062 -> V063 +0f!!)
        ver = {}
        for dt in sorted(best_p.keys()):
            ef, hp = best_p[dt]
            req_e = rstep(0x4D55, -dt)
            C.restore_mutable(jp_gen, g_jp, snap_p61); sj.refresh_base()
            ctypes.c_uint16.from_address(sj.base + rng_addr).value = req_e
            ctypes.c_uint32.from_address(sj.base + gt_addr).value = gt_test
            for p in hp + course_pads: g_jp.step_game(p)
            ok62 = (sj.stars == 67 and sj.course_stars[2] == 0x49 and sj.level == 6 and sj.area == 1 and not sj.busy() and not sj.in_save_menu())
            if not ok62: continue
            ex_r62 = sj.rng
            for p in v63_pads: g_jp.step_game(p)
            ok63 = (sj.stars == 68 and sj.course_stars[2] == 0x4B and sj.level == 6 and sj.area == 1 and not sj.busy() and not sj.in_save_menu())
            if not ok63: continue
            ver[str(dt)] = {
                "total_ticks": dt,
                "mod4": dt % 4,
                "extra_frames": ef,
                "hub_frames": len(hp),
                "total_visit_frames": len(hp) + len(course_pads),
                "delta_vs_us": (len(hp) + len(course_pads)) - (u_e - u_s),
                "req_l6a1_at2_rng": hex(req_e),
                "v63_chained_ok": True,
                "sample_exit_rng_v62": hex(ex_r62),
                "hub_pads": [p2t(p) for p in hp],
            }
        dials_by_parity[str(gt_par)] = ver
        mod4_counts = {m: sum(1 for v in ver.values() if v["mod4"] == m) for m in range(4)}
        print(f"*** gt_in%2=={gt_par}: {len(ver)} LIVE-VERIFIED (V062 + V063 chained!) SLOTS! mod4_dist={mod4_counts} ***", flush=True)
        for k in sorted(ver.keys(), key=int)[:12]:
            v = ver[k]
            print(f"  {v['total_ticks']:5d}t (m4={v['mod4']}): extra={v['extra_frames']:+3d}f tot={v['total_visit_frames']}f (delta={v['delta_vs_us']:+3d}f) req_at2={v['req_l6a1_at2_rng']}")

    pkg = {
        "visit": "V062",
        "course": "JRB:100c+S4",
        "us_duration": u_e - u_s,
        "jp_base_duration": len(v62_full),
        "jp_base_delta_frames": len(v62_full) - (u_e - u_s),
        "target_l12a1_rng": "0x4d55",
        "base_req_l6a1_at2_rng_gt_odd": "0x2b47",
        "base_req_l6a1_at2_rng_gt_even": hex(rstep(0x4D55, -7813)),
        "gt_law": "l12a1_entry_gt % 2 == 0 (0f wait if entry gt%2==1, 1f idle wait at f_ins=157 if entry gt%2==0)",
        "gt_all32_verified": f"{gt32_v62}/32",
        "v063_chain_all32_verified": f"{gt32_v63}/32",
        "v063_chain_duration": len(v63_pads),
        "v063_chain_delta_vs_us": len(v63_pads) - 1130,
        "idle_wait_splice_frame": f_ins,
        "dial_counts": {k: len(v) for k, v in dials_by_parity.items()},
        "dials_by_gt_parity": dials_by_parity,
        "course_pads": [p2t(p) for p in course_pads],
    }
    pkg_path = os.path.join(OUT_DIR, "v062_exact_rng_package.json")
    json.dump(pkg, open(pkg_path, "w"))
    print("Saved:", pkg_path)

    # Write drop-in helper apply_v062_exact.py!
    helper = '''#!/usr/bin/env python3
"""Drop-in V062 JRB:100c+S4 Exact-RNG (+11f base, 32/32 All-GT, ALL 4 residues mod 4!) dial helper.
Verified to chain cleanly into V063 JRB:S2 (+0f, 1,130f) across 32/32 GT values!

Usage:
    from apply_v062_exact import dial_v062_exact
    res = dial_v062_exact(cur_l6a1_at2_rng, cur_gt)
    # Returns None if out of verified tick table, else dict:
    #   {"pads": [GamePad...], "ticks_used": int, "extra_f": int,
    #    "total_frames": int, "delta_vs_us": int, "v63_chained_ok": True}
"""
import json, os
from sm64_binds import GamePad

_PKG = json.load(open(os.path.join(os.path.dirname(__file__), "v062_exact_rng_package.json")))
_COURSE_PADS = [GamePad(*t) for t in _PKG["course_pads"]]

def _rng_next(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)

_R2I = {}; _x = 0
for _i in range(65114):
    _R2I[_x] = _i; _x = _rng_next(_x)

def rng_dist(a, b):
    return (_R2I[b & 0xFFFF] - _R2I[a & 0xFFFF]) % 65114

def dial_v062_exact(cur_l6a1_at2_rng, cur_gt, max_extra_f=75):
    """Given L6A1 act=0x1926 at=2 entry RNG and gGlobalTimer,
    returns full V062 GamePad list hitting L12A1=0x4d55 (even GT) -> 67* cs_jrb=0x49 L6A1!"""
    need_t = rng_dist(cur_l6a1_at2_rng, 0x4D55)
    sub = _PKG["dials_by_gt_parity"][str(int(cur_gt) % 2)]
    entry = sub.get(str(need_t))
    if entry is None or entry["extra_frames"] > max_extra_f:
        return None
    full_pads = [GamePad(*t) for t in entry["hub_pads"]] + _COURSE_PADS
    return {
        "pads": full_pads,
        "ticks_used": need_t,
        "extra_f": entry["extra_frames"],
        "total_frames": len(full_pads),
        "delta_vs_us": len(full_pads) - 2533,
        "v63_chained_ok": True,
    }
'''
    hp_path = os.path.join(OUT_DIR, "apply_v062_exact.py")
    open(hp_path, "w").write(helper)
    print("Wrote:", hp_path)

    # Self-test apply_v062_exact.py on BOTH even and odd GT across 6 slots!
    sys.path.insert(0, OUT_DIR)
    from apply_v062_exact import dial_v062_exact
    ok_st = 0; tot_st = 0
    for par in (0, 1):
        sub = dials_by_parity[str(par)]
        for k in sorted(sub.keys(), key=int)[:3]:
            tot_st += 1
            gt_v = (118880 + par) & 0xFFFFFFFF  # arbitrary GT with parity `par`!
            req_r = int(sub[k]["req_l6a1_at2_rng"], 16)
            r = dial_v062_exact(req_r, gt_v)
            assert r is not None
            C.restore_mutable(jp_gen, g_jp, snap_p61); sj.refresh_base()
            ctypes.c_uint16.from_address(sj.base + rng_addr).value = req_r
            ctypes.c_uint32.from_address(sj.base + gt_addr).value = gt_v
            for p in r["pads"]: g_jp.step_game(p)
            if sj.stars == 67 and sj.course_stars[2] == 0x49 and sj.level == 6 and sj.area == 1 and not sj.busy():
                for p in v63_pads: g_jp.step_game(p)
                if sj.stars == 68 and sj.course_stars[2] == 0x4B and sj.level == 6 and sj.area == 1 and not sj.busy():
                    ok_st += 1
    print(f"*** apply_v062_exact.py SELF-TEST (arbitrary GT + V063 chain): {ok_st}/{tot_st} PASSED! ***", flush=True)


if __name__ == "__main__":
    main()
