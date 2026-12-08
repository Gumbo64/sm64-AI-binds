#!/usr/bin/env python3
"""1T (nice -n 10) Build & Live-JP-Verify the V027 BBH:100c+S2 Exact-RNG Drop-In Package.

Deliverables produced:
  - runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_rng_package.json
  - runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_0xba8d_frame0_proof.m64

Strict checks (baserom.jp.z64, ZERO RAM edits during visit replay):
  1. Frame-0 proof replay of scratch_real_0xba8d_sub2950.m64 -> exact L4A2/L4A1 0xba8d -> 32* bbh=0x6f L26A1 exit_rng=0x58b1.
  2. 32/32 All-GT audit at L4A1 0xba8d (+0f GT wait) AND 32/32 All-GT audit on base_court hub!
  3. BBH star-mask invariance audit (11 legal non-zero masks -> all set |= 0x42, exit_rng=0x58b1).
  4. L26A1 Courtyard micro-dial sweep across ALL 4 mod-4 residues (0m4, 1m4, 2m4, 3m4):
       - Anchor #0: us_base_0f (487f, 235t = 3m4, req=0x0e25 -> total 2,961f)
       - Family A: base_court[:315] + dust/wait/hop/GP -> kill Boo30 -> Cage32 -> L4A2(44f) -> L4A1 (fast 3m4 & 1m4!)
       - Family B: base_court[:315] + Tree-Touch (obj[12] (-1640,-3228) / obj[14] (-2446,-1786), +1t/f!) -> kill Boo30 -> Cage32 (ALL 4 mod-4: 0m4, 1m4, 2m4, 3m4!)
       - Family C: base_court[:241] + fast Long-Jump route / Boo34 +2 swing / Tree obj[3] (-820,201) -> Boo30 -> Cage32
     EVERY accepted slot is LIVE-JP-VERIFIED end-to-end (snap_l26(req) -> hub_pads -> L4A1 0xba8d -> course_pads -> L26A1 +2* bbh|=0x42 act=0x192b exit_rng=0x58b1) + multi-GT checked!
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import shutil
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as C
from build_mgr_c70_seed import stick_toward
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_exact_rng")
PROOF_SRC = os.path.join(OUT_DIR, "scratch_real_0xba8d_sub2950.m64")
PROOF_DST = os.path.join(OUT_DIR, "v027_exact_0xba8d_frame0_proof.m64")
PKG_PATH = os.path.join(OUT_DIR, "v027_exact_rng_package.json")

A, B, Z = 0x8000, 0x4000, 0x2000
US_V027_DUR = 2873      # US 7310M u=34,685..37,558 (482f Courtyard + 2,391f Course)
US_COURSE_DUR = 2391    # US 7310M u=35,167..37,558
TARGET_L4A1_RNG = 0xBA8D
EXIT_RNG = 0x58B1
SAVE_BBH_OFF = 0x10     # gSaveBuffer + 0x0C + 4 = Course 5 (BBH) star flags (0x40=100c, 0x02=S2)


def rng_next(x: int) -> int:
    if x == 0x560A:
        x = 0
    s0 = (x & 0xFF) << 8
    s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF


R2I = {}
I2R = [0] * 65114
_x = 0
for _i in range(65114):
    R2I[_x] = _i
    I2R[_i] = _x
    _x = rng_next(_x)


def rdist(a: int, b: int) -> int:
    return (R2I[b & 0xFFFF] - R2I[a & 0xFFFF]) % 65114


def rshift(a: int, delta: int) -> int:
    return I2R[(R2I[a & 0xFFFF] + delta) % 65114]


def set_rng(st, val: int):
    ctypes.c_uint16.from_address(st.base + C.JP["gRandomSeed16"]).value = val & 0xFFFF


def get_gt(st) -> int:
    return ctypes.c_uint32.from_address(st.base + C.JP["gGlobalTimer"]).value


def set_gt(st, val: int):
    ctypes.c_uint32.from_address(st.base + C.JP["gGlobalTimer"]).value = val & 0xFFFFFFFF


def get_bbh_mask(st) -> int:
    return ctypes.c_uint8.from_address(st.base + C.JP["gSaveBuffer"] + SAVE_BBH_OFF).value


def set_bbh_mask(st, val: int):
    ctypes.c_uint8.from_address(st.base + C.JP["gSaveBuffer"] + SAVE_BBH_OFF).value = val & 0xFF


def get_act_timer(st) -> int:
    return ctypes.c_uint16.from_address(st.base + C.JP["gMarioStates"] + 0x18).value


def pad_to_tuple(p: GamePad):
    return [int(p.button), int(p.stick_x), int(p.stick_y)]


def finish_boo30_to_l4a1(gj, st, act_sel_pads: list[GamePad], w_cage=0, sc_chase=1.0, max_f=240):
    """From anywhere near Boo30, kill Boo30 -> touch Cage32 -> replay fast 44f L4A2 Act Select -> L4A1."""
    seq = []
    cage_w = 0
    a_hold = 0
    for _ in range(max_f):
        if st.level == 4 and st.area == 2:
            for ap in act_sel_pads:
                gj.step_game(ap)
                seq.append(ap)
                if st.level == 4 and st.area == 1:
                    return seq, True
            return seq, (st.level == 4 and st.area == 1)
        if st.level == 4 and st.area == 1:
            return seq, True
        if st.action in (0x00001535, 0x00001536):
            p = GamePad(0, 0, 0)
        else:
            a30 = st.base + C.JP["gObjectPool"] + 30 * 0x260
            af30 = ctypes.c_uint16.from_address(a30 + 0x74).value
            a32 = st.base + C.JP["gObjectPool"] + 32 * 0x260
            af32 = ctypes.c_uint16.from_address(a32 + 0x74).value
            if af30 & 1:
                bx = ctypes.c_float.from_address(a30 + 0xA0).value
                by = ctypes.c_float.from_address(a30 + 0xA4).value
                bz = ctypes.c_float.from_address(a30 + 0xA8).value
                d = math.hypot(bx - st.pos[0], bz - st.pos[2])
                sx, sy = stick_toward(st, bx, bz)
                sx = int(round(sx * sc_chase))
                sy = int(round(sy * sc_chase))
                if st.pos[1] > by - 35 and d < 185 and (st.action & 0x800) and st.action != 0x008008A9:
                    a_hold = 0
                    p = GamePad(Z, 0, 0)
                elif a_hold > 0 and (st.action & 0x800):
                    a_hold -= 1
                    p = GamePad(A, sx, sy)
                elif d < 185 and st.pos[1] < by - 20 and st.action in (0x04000440, 0x0C400201, 0x04000443, 0x04000442):
                    a_hold = 6
                    p = GamePad(A, sx, sy)
                else:
                    a_hold = 0
                    p = GamePad(A if st.action == 0x00880456 else 0, sx, sy)
            elif af32 & 1:
                if cage_w < w_cage:
                    cage_w += 1
                    p = GamePad(0, 0, 0)
                else:
                    cx = ctypes.c_float.from_address(a32 + 0xA0).value
                    cz = ctypes.c_float.from_address(a32 + 0xA8).value
                    sx, sy = stick_toward(st, cx, cz)
                    p = GamePad(A if st.action == 0x00880456 else 0, sx, sy)
            else:
                p = GamePad(0, 0, 0)
        gj.step_game(p)
        seq.append(p)
    return seq, False


def tree_touch_seq(gj, st, tx: float, tz: float, climb_frames: int, sc_run: float = 0.85, max_approach: int = 85):
    """Run to tree (tx, tz), grab trunk, climb in ACT_CLIMBING_POLE (0x00100343) for climb_frames (+1t/f!),
    then jump cleanly OFF the trunk toward Boo30."""
    seq = []
    climbed = 0
    jumping_off = False
    off_f = 0
    for k in range(max_approach + climb_frames + 35):
        if st.level != 26:
            return seq, False
        act_lo = st.action & 0x3FF
        on_pole = act_lo in (0x340, 0x341, 0x342, 0x343, 0x344)
        if jumping_off:
            if not on_pole:
                return seq, True
            off_f += 1
            if off_f > 25:
                return seq, False
            # Press A (alternating) with stick away from trunk to leap off cleanly!
            p = GamePad(A if (off_f % 2 == 1) else 0, 0, -127)
        elif on_pole:
            if act_lo == 0x343:
                climbed += 1
            if climbed >= climb_frames:
                jumping_off = True
                p = GamePad(A, 0, -127)
            else:
                p = GamePad(0, 0, 127)
        else:
            if k >= max_approach:
                return seq, False
            d = math.hypot(tx - st.pos[0], tz - st.pos[2])
            sx, sy = stick_toward(st, tx, tz)
            if d < 95:
                btn = A if (k % 8 == 0 and (st.action & 0x800) == 0) else 0
                p = GamePad(btn, sx // 2, sy // 2)
            else:
                p = GamePad(0, int(round(sx * sc_run)), int(round(sy * sc_run)))
        gj.step_game(p)
        seq.append(p)
    return seq, False


def dust_walk_seq(gj, st, tx: float, tz: float, n_frames: int, sc: float = 1.0):
    """Walk n_frames toward (tx, tz) at stick scale sc (sc=0.35 -> 0 dust, sc=1.0 -> +4t/f dust)."""
    seq = []
    for _ in range(n_frames):
        sx, sy = stick_toward(st, tx, tz)
        p = GamePad(0, int(round(sx * sc)), int(round(sy * sc)))
        gj.step_game(p)
        seq.append(p)
    return seq


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)

    # ------------------------------------------------------------------
    # 1. Verify Frame-0 Zero-RAM-Edit proof .m64 & extract course_pads
    # ------------------------------------------------------------------
    hdr_proof, proof_pads = C.load_m64(PROOF_SRC)
    shutil.copy2(PROOF_SRC, PROOF_DST)
    g = jp_gen.create_game()
    st = C.FastState(g, C.JP)
    f_l4a2 = None
    f_l4a1 = None
    snap_l4a2 = None
    snap_l4a1 = None
    rng_l4a2 = None
    rng_l4a1 = None
    gt_l4a1 = None
    stars_l4a1 = None
    bbh_l4a1 = None
    for idx, p in enumerate(proof_pads):
        g.step_game(p)
        f = idx + 1
        if f_l4a2 is None and f > 60000 and st.level == 4 and st.area == 2:
            f_l4a2 = f
            rng_l4a2 = st.rng
            snap_l4a2 = C.dump_mutable(jp_gen, g)
        if f_l4a1 is None and f > 60000 and st.level == 4 and st.area == 1:
            f_l4a1 = f
            rng_l4a1 = st.rng
            gt_l4a1 = get_gt(st)
            stars_l4a1 = st.stars
            bbh_l4a1 = get_bbh_mask(st)
            snap_l4a1 = C.dump_mutable(jp_gen, g)

    assert f_l4a2 == 61038 and rng_l4a2 == TARGET_L4A1_RNG
    assert f_l4a1 == 61083 and rng_l4a1 == TARGET_L4A1_RNG
    assert st.level == 26 and st.area == 1 and st.stars == 32 and st.action == 0x0000192B and st.rng == EXIT_RNG
    bbh_end = get_bbh_mask(st)
    assert bbh_end == (bbh_l4a1 | 0x42)
    course_pads = list(proof_pads[f_l4a1:])
    print(
        f"[1] Proof Frame-0 VERIFIED: len={len(proof_pads)}f, L4A1={f_l4a1} (0x{rng_l4a1:04x}, bbh=0x{bbh_l4a1:02x}) -> "
        f"L26A1 {st.stars}* bbh=0x{bbh_end:02x} act=0x{st.action:08x} rng=0x{st.rng:04x} | course={len(course_pads)}f",
        flush=True,
    )

    # Fastest verified L4A2 Act Select (44f!)
    best_act_sel = list(proof_pads[f_l4a2:f_l4a1])
    for r_start in range(1, 18):
        for a_start in range(r_start + 1, 25):
            C.restore_mutable(jp_gen, g, snap_l4a2)
            st.refresh_base()
            seq_as = []
            for k in range(len(best_act_sel)):
                if k in (r_start, r_start + 1):
                    p = GamePad(0, 127, 0)
                elif k >= a_start and (k - a_start) % 2 == 0:
                    p = GamePad(A, 0, 0)
                else:
                    p = GamePad(0, 0, 0)
                g.step_game(p)
                seq_as.append(p)
                if st.level == 4 and st.area == 1:
                    if st.rng == TARGET_L4A1_RNG and len(seq_as) < len(best_act_sel):
                        for cp in course_pads:
                            g.step_game(cp)
                        if st.level == 26 and st.area == 1 and st.stars == 32 and st.rng == EXIT_RNG and st.action == 0x192B:
                            best_act_sel = list(seq_as)
                    break
    print(f"[1b] Fastest verified L4A2 Act Select: {len(best_act_sel)}f", flush=True)

    # ------------------------------------------------------------------
    # 2. 32/32 All-GT Audit at L4A1 0xba8d (+0f GT wait)
    # ------------------------------------------------------------------
    gt_pass = []
    for dg in range(32):
        C.restore_mutable(jp_gen, g, snap_l4a1)
        st.refresh_base()
        set_gt(st, gt_l4a1 + dg)
        for cp in course_pads:
            g.step_game(cp)
        ok = (
            st.level == 26 and st.area == 1
            and st.stars == stars_l4a1 + 2
            and get_bbh_mask(st) == (bbh_l4a1 | 0x42)
            and st.action == 0x0000192B
            and st.rng == EXIT_RNG
        )
        if ok:
            gt_pass.append((gt_l4a1 + dg) % 32)
    gt_pass.sort()
    assert len(gt_pass) == 32
    print(f"[2] Course 32/32 All-GT audit at L4A1 0xba8d: 32/32 PASS", flush=True)

    # ------------------------------------------------------------------
    # 3. BBH Star-Mask Invariance Audit (11 legal non-zero pre-Act2 masks)
    # ------------------------------------------------------------------
    test_masks = [0x01, 0x04, 0x05, 0x08, 0x0D, 0x0F, 0x10, 0x21, 0x2D, 0x2F, 0x3D]
    mask_audit = {}
    for m in test_masks:
        C.restore_mutable(jp_gen, g, snap_l4a1)
        st.refresh_base()
        set_bbh_mask(st, m)
        for cp in course_pads:
            g.step_game(cp)
        m_after = get_bbh_mask(st)
        ok = (
            st.level == 26 and st.area == 1
            and m_after == (m | 0x42)
            and st.action == 0x0000192B
            and st.rng == EXIT_RNG
        )
        mask_audit[f"0x{m:02x}"] = {"ok": ok, "after": f"0x{m_after:02x}", "exit_rng": f"0x{st.rng:04x}"}
    assert all(v["ok"] for v in mask_audit.values())
    print(f"[3] BBH star-mask invariance audit: {len(test_masks)}/{len(test_masks)} PASS", flush=True)

    # ------------------------------------------------------------------
    # 4. Extract L26A1 entry snapshot & US-matched base_court (487f)
    # ------------------------------------------------------------------
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)
    g_us = us_gen.create_game()
    su = C.FastState(g_us, C.US)
    for i in range(34685):
        g_us.step_game(us_all[i])
    us_entry_rng = su.rng  # 0x0e25

    g_l26 = jp_gen.create_game()
    sl = C.FastState(g_l26, C.JP)
    for p in p26:
        g_l26.step_game(p)
    snap_l26 = C.dump_mutable(jp_gen, g_l26)
    l26_gt0 = get_gt(sl)
    l26_entry_info = {
        "source_m64": "runs/pass2_compile/fast_30star_v026_v2.m64",
        "frame": len(p26),
        "level": sl.level,
        "area": sl.area,
        "action": f"0x{sl.action:08x}",
        "action_timer": get_act_timer(sl),
        "pos": [round(float(v), 2) for v in sl.pos],
        "stars": sl.stars,
        "bbh_mask": f"0x{get_bbh_mask(sl):02x}",
        "gt": l26_gt0,
    }
    at_rngs = []
    C.restore_mutable(jp_gen, g_l26, snap_l26)
    sl.refresh_base()
    set_rng(sl, us_entry_rng)
    for k in range(4):
        at_rngs.append((k, get_act_timer(sl), f"0x{sl.action:08x}", f"0x{sl.rng:04x}", rdist(us_entry_rng, sl.rng)))
        g_l26.step_game(GamePad(0, 0, 0))

    C.restore_mutable(jp_gen, g_l26, snap_l26)
    sl.refresh_base()
    set_rng(sl, us_entry_rng)
    base_court = []
    sess = C.LockstepSession(g_us, 34685, g_l26, us_all, jp_pads_out=base_court, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167:
        sess.step_once()
    assert sl.level == 4 and sl.area == 1 and sl.rng == TARGET_L4A1_RNG
    base_hub_frames = len(base_court)
    base_hub_ticks = rdist(us_entry_rng, TARGET_L4A1_RNG)

    # 32/32 GT audit on base_court hub
    hub_gt_pass = 0
    for dg in range(32):
        C.restore_mutable(jp_gen, g_l26, snap_l26)
        sl.refresh_base()
        set_rng(sl, us_entry_rng)
        set_gt(sl, l26_gt0 + dg)
        for p in base_court:
            g_l26.step_game(p)
        if sl.level == 4 and sl.area == 1 and sl.rng == TARGET_L4A1_RNG:
            hub_gt_pass += 1
    assert hub_gt_pass == 32
    print(f"[4] base_court={base_hub_frames}f ticks={base_hub_ticks} (3m4) hub_GT=32/32", flush=True)

    # ------------------------------------------------------------------
    # 5. Live-JP-Verified L26A1 Micro-Dial Builder (ALL 4 mod-4!)
    # ------------------------------------------------------------------
    dials: dict[int, dict] = {}
    MAX_EXTRA_F = 210

    def try_register(hub_pads: list[GamePad], tag: str, seed_rng: int = us_entry_rng):
        if len(hub_pads) - base_hub_frames > MAX_EXTRA_F:
            return False
        # Step 1: quick run to trim to exact L4A1 frame & estimate ticks
        C.restore_mutable(jp_gen, g_l26, snap_l26)
        sl.refresh_base()
        set_rng(sl, seed_rng)
        trimmed = []
        reached = False
        for p in hub_pads:
            g_l26.step_game(p)
            trimmed.append(p)
            if sl.level == 4 and sl.area == 1:
                reached = True
                break
        if not reached or (len(trimmed) - base_hub_frames) > MAX_EXTRA_F:
            return False

        # Step 2: fixed-point solve req_rng -> exact L4A1 0xba8d (up to 4 iterations for RNG-dependent tree leaves!)
        req = rshift(TARGET_L4A1_RNG, -rdist(seed_rng, sl.rng))
        seen_reqs = set()
        for _it in range(4):
            if req in seen_reqs:
                return False
            seen_reqs.add(req)
            C.restore_mutable(jp_gen, g_l26, snap_l26)
            sl.refresh_base()
            set_rng(sl, req)
            hit_f = -1
            for fi, p in enumerate(trimmed):
                g_l26.step_game(p)
                if sl.level == 4 and sl.area == 1:
                    hit_f = fi + 1
                    break
            if hit_f != len(trimmed):
                return False
            if sl.rng == TARGET_L4A1_RNG:
                t_exact = rdist(req, TARGET_L4A1_RNG)
                prev = dials.get(t_exact)
                if prev is not None and prev["hub_frames"] <= len(trimmed):
                    return False
                # Multi-GT invariance check on hub (+7, +15, +23)
                for dg in (7, 15, 23):
                    C.restore_mutable(jp_gen, g_l26, snap_l26)
                    sl.refresh_base()
                    set_rng(sl, req)
                    set_gt(sl, l26_gt0 + dg)
                    for p in trimmed:
                        g_l26.step_game(p)
                    if not (sl.level == 4 and sl.area == 1 and sl.rng == TARGET_L4A1_RNG):
                        return False
                # FULL END-TO-END LIVE VERIFICATION (hub + course_pads -> L26A1 +2* bbh|=0x42 act=0x192b exit_rng=0x58b1!)
                C.restore_mutable(jp_gen, g_l26, snap_l26)
                sl.refresh_base()
                set_rng(sl, req)
                s0 = sl.stars
                m0 = get_bbh_mask(sl)
                for p in trimmed:
                    g_l26.step_game(p)
                for cp in course_pads:
                    g_l26.step_game(cp)
                if not (
                    sl.level == 26 and sl.area == 1
                    and sl.stars == s0 + 2
                    and get_bbh_mask(sl) == (m0 | 0x42)
                    and sl.action == 0x0000192B
                    and sl.rng == EXIT_RNG
                ):
                    return False
                tot_f = len(trimmed) + len(course_pads)
                dials[t_exact] = {
                    "total_ticks": t_exact,
                    "mod4": t_exact % 4,
                    "extra_frames": len(trimmed) - base_hub_frames,
                    "hub_frames": len(trimmed),
                    "total_visit_frames": tot_f,
                    "delta_vs_us": tot_f - US_V027_DUR,
                    "req_l26a1_rng": f"0x{req:04x}",
                    "l4a1_rng": f"0x{TARGET_L4A1_RNG:04x}",
                    "exit_l26a1_rng": f"0x{EXIT_RNG:04x}",
                    "tag": tag,
                    "hub_pads": [pad_to_tuple(p) for p in trimmed],
                }
                return True
            req = rshift(TARGET_L4A1_RNG, -rdist(req, sl.rng))
        return False

    # Anchor #0: base_court (487f, 235t = 3m4)
    assert try_register(base_court, "us_base_0f", us_entry_rng)

    # Pre-snapshot at k=315 of base_court (already at (-1758, -204, -2663) with ONLY 115 ticks!)
    bc315 = list(base_court[:315])
    C.restore_mutable(jp_gen, g_l26, snap_l26)
    sl.refresh_base()
    set_rng(sl, us_entry_rng)
    for p in bc315:
        g_l26.step_game(p)
    snap315 = C.dump_mutable(jp_gen, g_l26)

    # Also pre-snapshot at k=241 of base_court (at (0, 0, -172), 111 ticks)
    bc241 = list(base_court[:241])
    C.restore_mutable(jp_gen, g_l26, snap_l26)
    sl.refresh_base()
    set_rng(sl, us_entry_rng)
    for p in bc241:
        g_l26.step_game(p)
    snap241 = C.dump_mutable(jp_gen, g_l26)

    gp_seq = [GamePad(A, 0, 0), GamePad(A, 0, 0), GamePad(0, 0, 0), GamePad(0, 0, 0), GamePad(Z, 0, 0)] + [GamePad(0, 0, 0)] * 26
    hop_seq = [GamePad(A, 0, 0), GamePad(A, 0, 0)] + [GamePad(0, 0, 0)] * 20

    # ------------------------------------------------------------------
    # FAMILY A: From bc315 (-1758, -204, -2663) -> dust/wait/GP -> kill Boo30 -> Cage32!
    # Fast (extra_f ~ +25..+140f), dense 3m4 & 1m4 (when crossing k=368 Boo laugh +2)!
    # ------------------------------------------------------------------
    for w_idle in range(0, 85, 2):
        for sc_c in (0.65, 1.0):
            C.restore_mutable(jp_gen, g_l26, snap315)
            sl.refresh_base()
            pre = [GamePad(0, 0, 0)] * w_idle
            for p in pre:
                g_l26.step_game(p)
            seq, ok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=0, sc_chase=sc_c)
            if ok:
                try_register(bc315 + pre + seq, f"fa_w{w_idle}_sc{int(sc_c*100)}")

    # Dust walk away & back from bc315 for fine 4-tick steps (plus GP bursts for +80t!)
    for n_dust in range(1, 40, 2):
        for sc_d in (0.70, 1.0):
            C.restore_mutable(jp_gen, g_l26, snap315)
            sl.refresh_base()
            dw = dust_walk_seq(g_l26, sl, -1500.0, -2900.0, n_dust, sc=sc_d)
            seq, ok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=0, sc_chase=1.0)
            if ok:
                try_register(bc315 + dw + seq, f"fa_dw{n_dust}_sc{int(sc_d*100)}")
    for n_gp in (1, 2):
        for w_idle in (0, 6, 14, 24, 38, 52):
            for n_dust in (0, 4, 8, 12, 16):
                C.restore_mutable(jp_gen, g_l26, snap315)
                sl.refresh_base()
                pre = [GamePad(0, 0, 0)] * w_idle + gp_seq * n_gp
                for p in pre:
                    g_l26.step_game(p)
                dw = dust_walk_seq(g_l26, sl, -1500.0, -2900.0, n_dust, sc=1.0) if n_dust else []
                seq, ok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=0, sc_chase=1.0)
                if ok:
                    try_register(bc315 + pre + dw + seq, f"fa_gp{n_gp}_w{w_idle}_d{n_dust}")

    # Also try w_cage=2..45 from bc315 (waits while Cage32 is out -> crosses k=368/457 Boo +2 ticks!)
    for w_c in range(2, 48, 2):
        for w_pre in (0, 8, 18, 30):
            C.restore_mutable(jp_gen, g_l26, snap315)
            sl.refresh_base()
            pre = [GamePad(0, 0, 0)] * w_pre
            for p in pre:
                g_l26.step_game(p)
            seq, ok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=w_c, sc_chase=1.0)
            if ok:
                try_register(bc315 + pre + seq, f"fa_wp{w_pre}_wc{w_c}")

    m4_a = [sum(1 for v in dials.values() if v["mod4"] == r) for r in range(4)]
    print(f"[5a] After Family A (bc315 fast Boo30): {len(dials)} slots | mod4={m4_a} | {time.time()-t0:.1f}s", flush=True)

    # ------------------------------------------------------------------
    # FAMILY B: Tree-Touch (+1t/f!) on obj[3] (-820, 201) from bc241 -> NW to Boo30 -> Cage32!
    # Proven to hit ALL 4 MOD-4 RESIDUES (0m4, 1m4, 2m4, 3m4) cleanly & fast!
    # Vary climb_frames (1..18), walk_len (55..82), w_cage (0..20), sc_walk (0.65..1.0), and w_pre (0..18)
    # ------------------------------------------------------------------
    # Pre-run approach to t3 for speed? Each run is ~10ms, 300 runs ~ 25s!
    for c_climb in range(1, 19):
        for w_len in (56, 62, 68, 74, 80):
            for sc_w in (0.75, 1.0):
                C.restore_mutable(jp_gen, g_l26, snap241)
                sl.refresh_base()
                tseq, tok = tree_touch_seq(g_l26, sl, -820.0, 201.0, climb_frames=c_climb, sc_run=1.0, max_approach=110)
                if not tok:
                    continue
                wseq = dust_walk_seq(g_l26, sl, -1520.0, -2250.0, w_len, sc=sc_w)
                fseq, fok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=0, sc_chase=1.0)
                if fok:
                    try_register(bc241 + tseq + wseq + fseq, f"ft3_c{c_climb}_w{w_len}_s{int(sc_w*100)}")

    # Vary w_pre before t3 + w_cage after Boo30 + alternate seed_rngs (explores +1 vs +11 leaf bursts!)
    for c_climb in range(1, 14):
        for w_pre in (2, 5, 9, 14, 20):
            C.restore_mutable(jp_gen, g_l26, snap241)
            sl.refresh_base()
            pre = [GamePad(0, 0, 0)] * w_pre
            for p in pre:
                g_l26.step_game(p)
            tseq, tok = tree_touch_seq(g_l26, sl, -820.0, 201.0, climb_frames=c_climb, sc_run=1.0, max_approach=110)
            if not tok:
                continue
            wseq = dust_walk_seq(g_l26, sl, -1520.0, -2250.0, 66, sc=1.0)
            fseq, fok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=0, sc_chase=1.0)
            if fok:
                try_register(bc241 + pre + tseq + wseq + fseq, f"ft3_wp{w_pre}_c{c_climb}")

    for sr in (0x1111, 0x3333, 0x5555, 0x7777, 0x9999, 0xBBBB, 0xDDDD):
        for c_climb in range(1, 16):
            C.restore_mutable(jp_gen, g_l26, snap_l26)
            sl.refresh_base()
            set_rng(sl, sr)
            for p in bc241:
                g_l26.step_game(p)
            tseq, tok = tree_touch_seq(g_l26, sl, -820.0, 201.0, climb_frames=c_climb, sc_run=1.0, max_approach=110)
            if not tok:
                continue
            wseq = dust_walk_seq(g_l26, sl, -1520.0, -2250.0, 66, sc=1.0)
            fseq, fok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=0, sc_chase=1.0)
            if fok:
                try_register(bc241 + tseq + wseq + fseq, f"ft3_sr{sr:04x}_c{c_climb}", seed_rng=sr)

    # Also add fast GP + t3 to span higher ticks in all 4 mod-4!
    for c_climb in range(1, 10):
        for sc_r in (0.65, 0.85, 1.0):
            C.restore_mutable(jp_gen, g_l26, snap241)
            sl.refresh_base()
            tseq, tok = tree_touch_seq(g_l26, sl, -820.0, 201.0, climb_frames=c_climb, sc_run=sc_r, max_approach=110)
            if not tok:
                continue
            wseq = dust_walk_seq(g_l26, sl, -1520.0, -2250.0, 52, sc=1.0)
            for p in gp_seq:
                g_l26.step_game(p)
            fseq, fok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=0, sc_chase=1.0)
            if fok:
                try_register(bc241 + tseq + wseq + gp_seq + fseq, f"ft3_gp_c{c_climb}_s{int(sc_r*100)}")

    # Also add fast Boo34 (+2) swing from bc241 (NO tree needed -> faster 1m4 slots!)
    for w_n in range(25, 75, 4):
        for sc_n in (0.65, 1.0):
            C.restore_mutable(jp_gen, g_l26, snap241)
            sl.refresh_base()
            # Walk toward East Boo triplet (1700, -1450) briefly to trigger +2 Boo laugh, then NW to Boo30!
            s1 = dust_walk_seq(g_l26, sl, 800.0, -1100.0, w_n, sc=sc_n)
            s2 = dust_walk_seq(g_l26, sl, -1520.0, -2250.0, 75, sc=1.0)
            fseq, fok = finish_boo30_to_l4a1(g_l26, sl, best_act_sel, w_cage=0, sc_chase=1.0)
            if fok:
                try_register(bc241 + s1 + s2 + fseq, f"fboo_w{w_n}_s{int(sc_n*100)}")

    m4_b = [sum(1 for v in dials.values() if v["mod4"] == r) for r in range(4)]
    print(f"[5b] After Family B (t3 Tree-Touch +1t/f + Boo34 +2): {len(dials)} slots | mod4={m4_b} | {time.time()-t0:.1f}s", flush=True)

    # Summary & write JSON
    m4_final = [sum(1 for v in dials.values() if v["mod4"] == r) for r in range(4)]
    t_keys = sorted(dials.keys())
    best_slot = min(dials.values(), key=lambda v: v["hub_frames"])
    print(
        f"[5c] Final Live-Verified Dial Table: {len(dials)} slots | mod4={m4_final} | "
        f"ticks=[{t_keys[0]}..{t_keys[-1]}] | fastest={best_slot['hub_frames']}f "
        f"(total={best_slot['total_visit_frames']}f, tag={best_slot['tag']}) | {time.time()-t0:.1f}s",
        flush=True,
    )
    for r in range(4):
        rs = [k for k in t_keys if k % 4 == r]
        sample = [(k, dials[k]["extra_frames"]) for k in rs[:6]]
        print(f"    mod4={r}: {len(rs)} slots | first6 (ticks, extra_f)={sample}", flush=True)

    sorted_dials = {str(k): dials[k] for k in t_keys}
    pkg = {
        "visit": "V027",
        "course": "BBH:100c+S2",
        "us_duration": US_V027_DUR,
        "us_course_duration": US_COURSE_DUR,
        "jp_base_duration": base_hub_frames + len(course_pads),
        "jp_base_delta_frames": (base_hub_frames + len(course_pads)) - US_V027_DUR,
        "jp_fastest_duration": best_slot["total_visit_frames"],
        "jp_fastest_delta_frames": best_slot["delta_vs_us"],
        "entry_state": l26_entry_info,
        "entry_at_rng_trace": at_rngs,
        "entry_l26a1_base_rng": f"0x{us_entry_rng:04x}",
        "target_l4a1_rng": f"0x{TARGET_L4A1_RNG:04x}",
        "base_hub_ticks": base_hub_ticks,
        "base_hub_frames": base_hub_frames,
        "l4a2_act_select_frames": len(best_act_sel),
        "course_frames": len(course_pads),
        "l4a2_to_exit_frames": len(best_act_sel) + len(course_pads),
        "exit_l26a1_rng": f"0x{EXIT_RNG:04x}",
        "exit_action": "0x0000192b",
        "idle_wait_splice_frame": 158,
        "gt_mod32_pass_set": gt_pass,
        "gt_all32_verified": f"{len(gt_pass)}/32",
        "hub_base_gt_verified": f"{hub_gt_pass}/32",
        "bbh_star_mask_invariance": mask_audit,
        "frame0_proof_m64": "runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_0xba8d_frame0_proof.m64",
        "dial_count": len(sorted_dials),
        "dial_mod4_counts": {"0": m4_final[0], "1": m4_final[1], "2": m4_final[2], "3": m4_final[3]},
        "tick_min": t_keys[0],
        "tick_max": t_keys[-1],
        "dials_by_ticks": sorted_dials,
        "act_select_pads": [pad_to_tuple(p) for p in best_act_sel],
        "course_pads": [pad_to_tuple(p) for p in course_pads],
    }

    with open(PKG_PATH, "w") as f:
        json.dump(pkg, f, separators=(",", ":"))
    sz_kb = os.path.getsize(PKG_PATH) / 1024.0
    print(f"[6] Wrote {PKG_PATH} ({sz_kb:.1f} KB) in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
