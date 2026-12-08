#!/usr/bin/env python3
"""1T (nice -n 10) Dense y=2714 Ledge TTC->TTC(RANDOM=2) Micro-Dialer + Fast 3F v3 Tree Search (#353).

Finds 0f-clock-revolution-wait Ordering A chains:
  V094 -> RRx5 (4,593f) -> V100 (FAST=1, 633f) -> V100->V101 (TTC->TTC RANDOM=2, 266..288f, EXACT 0x7316!)
       -> V101..V105 (4,029f) -> V106 WMotR (1,496f) -> V107 BitS (1,899f) -> V108 Bowser 3 (1,109f)
  = ~14,025..14,045f (-158f to -178f vs #341's 14,203f!)
for BOTH:
  - Anchor 1: 0x0680 (V094 0x88bd, #341 / #345 master_pass2)
  - Anchor 2: 0x16c3 (V094 0xf620 +13f, #344 -> +0f dial from @scout-6 2F!)
"""
from __future__ import annotations

import ctypes
import itertools
import json
import math
import os
import struct
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_S1 = f"{ROOT}/runs/old_star_opt/scout-1/ttc_random2"
OUT_DIR = f"{ROOT}/runs/old_star_opt/scout-3/3f_v3_polish"
os.makedirs(OUT_DIR, exist_ok=True)

A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000
NEUT = GamePad(0, 0, 0)
POOL = C.JP["gObjectPool"]
TTC_OFF = C.JP["gTTCSpeedSetting"]
AS_TMR_OFF = C.JP["sActSelectorMenuTimer"]
AS_INIT_OFF = C.JP["sInitSelectedActNum"]
SF_OFF = C.JP["sSelectionFlags"]


def read_i16(g, addr): return struct.unpack("<h", g.read_memory(addr, 2))[0]
def read_u16(g, addr): return struct.unpack("<H", g.read_memory(addr, 2))[0]
def read_sb(g): return bytes(g.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
def min_roll(g): return struct.unpack("<i", g.read_memory(POOL + 36 * 0x260 + 0xD8, 4))[0] & 0xFFFF


def set_rng(sj, val: int):
    ctypes.c_uint16.from_address(sj.base + C.JP["gRandomSeed16"]).value = val & 0xFFFF


def rng_step(x: int) -> int:
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF


IDX = {}
_v = 0
for _i in range(65114):
    IDX[_v] = _i
    _v = rng_step(_v)


def rdist(a: int, b: int) -> int:
    return (IDX[b & 0xFFFF] - IDX[a & 0xFFFF]) % 65114


def steer_to(sj, tx: float, tz: float, btn: int = 0, mag: float = 127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return GamePad(
        btn,
        int(max(-127, min(127, round(-mag * math.sin(rel))))),
        int(max(-127, min(127, round(mag * math.cos(rel))))),
    )


def load_sl(path, start):
    return list(C.load_m64(path)[1][start:])


def build_ttc2ttc_ledge_dials(gen, us_gen):
    """Build 35+ live-verified 0f-rev-wait TTC->TTC(RANDOM=2) slots on y=2714 clock ledge (266..296f)."""
    _, us_all = C.load_m64(C.US_M64)
    _, p100 = C.load_m64(f"{ROOT}/tools/jp_port/chain/v100.m64")
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in p100: g.step_game(p)
    snap_p100 = C.dump_mutable(gen, g)

    gu = us_gen.create_game()
    for i in range(120039): gu.step_game(us_all[i])
    base_hub = []
    sess = C.LockstepSession(gu, 120039, g, us_all, jp_pads_out=base_hub, prev_jp_btn=p100[-1].button, jp_gen=gen)
    while sess.u_idx < 120315 and not (sj.level == 14 and sj.area == 2):
        sess.step_once()
    assert sj.level == 14 and sj.area == 2 and read_u16(g, TTC_OFF) == 2

    dials: dict[int, tuple[int, list[GamePad], str]] = {}

    def register(pads, tag):
        ts = []
        hit_f = None
        for rt in (0x1234, 0xabcd):
            C.restore_mutable(gen, g, snap_p100); sj.refresh_base(); set_rng(sj, rt)
            ok = False
            for k, p in enumerate(pads, 1):
                g.step_game(p)
                if sj.level == 14 and sj.area == 2:
                    if read_u16(g, TTC_OFF) == 2:
                        ok = True; hit_f = k; ts.append(rdist(rt, sj.rng))
                    break
            if not ok:
                return
        if len(ts) == 2 and ts[0] == ts[1]:
            t = ts[0]
            if hit_f <= 298 and (t not in dials or hit_f < dials[t][0]):
                dials[t] = (hit_f, list(pads[:hit_f]), tag)

    register(base_hub, "us_base_266f")

    # Pre-k=182 stick scaling (hits 135..147t at 266f!)
    for k0 in range(161, 171):
        for dur in (1, 2, 3, 4, 5, 6):
            for sc in (0.35, 0.50, 0.70):
                cand = list(base_hub)
                for j in range(k0, min(172, k0 + dur)):
                    p = cand[j]
                    cand[j] = GamePad(p.button, int(round(p.stick_x * sc)), int(round(p.stick_y * sc)))
                register(cand, f"pre_{k0}_{dur}_{int(sc*100)}")

    # Snapshot at k=182 (y=2714 clock ledge, r36=0x9400, 32f of RANDOM(2) remaining!)
    pre182 = list(base_hub[:182])
    C.restore_mutable(gen, g, snap_p100); sj.refresh_base()
    for p in pre182: g.step_game(p)
    snap182 = C.dump_mutable(gen, g)

    # Helper: from current state on y=2714 ledge, run into clock (z=7265) cleanly!
    def enter_clock(seq):
        prev_a = False
        for _ in range(95):
            if sj.level == 14 and sj.area == 2: return True
            if sj.level == 14 or sj.action == 0x00001300:
                g.step_game(NEUT); seq.append(NEUT); continue
            if sj.pos[1] < 2680: return False
            # Jump when close to clock face (z >= 7160) OR walk straight into clock trigger!
            btn = A_BTN if (sj.pos[2] >= 7140 and sj.action in (0x0c400201, 0x04000440, 0x04000470, 0x04000471) and not prev_a) else 0
            p = steer_to(sj, -205.0, 7450.0, btn, 127.0)
            prev_a = (p.button == A_BTN)
            g.step_game(p); seq.append(p)
        return sj.level == 14 and sj.area == 2

    # Strategy A: Rollout at j=0 (or j=1,2), then run/zig-zag EAST-WEST along y=2714 ledge (z=7130, x in [-370..-40])
    # for n_dust = 0..24 frames -> burns +4t EVERY SINGLE FRAME while staying safely on y=2714!
    for roll_j in (-1, 0, 1, 2):
        for n_dust in range(0, 26):
            for mag in (40.0, 75.0, 100.0, 127.0):
                for flip_p in (4, 8, 16, 30):
                    C.restore_mutable(gen, g, snap182); sj.refresh_base()
                    seq = []
                    ok_stay = True
                    for j in range(n_dust):
                        tx = -60.0 if ((j // flip_p) % 2 == 0) else -350.0
                        tz = 7135.0
                        btn = A_BTN if j == roll_j else 0
                        p = steer_to(sj, tx, tz, btn, mag)
                        g.step_game(p); seq.append(p)
                        if sj.level == 14 or sj.pos[1] < 2680:
                            ok_stay = (sj.level == 14)
                            break
                    if ok_stay and enter_clock(seq):
                        if read_u16(g, TTC_OFF) == 2:
                            register(pre182 + seq, f"zz_r{roll_j}_n{n_dust}_m{int(mag)}_p{flip_p}")

    # Strategy B: Jump + Ground Pound (+80t!) right after rollout on y=2714 ledge -> enters clock with +80..+140t STILL in RANDOM(2)!
    for n_pre in range(0, 8):
        for z_wait in (1, 2, 3, 4):
            for n_post in range(0, 8):
                C.restore_mutable(gen, g, snap182); sj.refresh_base()
                seq = []
                # Rollout at j=0
                p = steer_to(sj, -180.0, 7135.0, A_BTN, 127.0)
                g.step_game(p); seq.append(p)
                for _ in range(n_pre):
                    p = steer_to(sj, -180.0, 7135.0, 0, 127.0)
                    g.step_game(p); seq.append(p)
                # Short jump + Z GP!
                p = steer_to(sj, -205.0, 7150.0, A_BTN, 127.0)
                g.step_game(p); seq.append(p)
                for _ in range(z_wait):
                    p = steer_to(sj, -205.0, 7150.0, 0, 127.0)
                    g.step_game(p); seq.append(p)
                p = GamePad(Z_BTN, 0, 0)
                g.step_game(p); seq.append(p)
                for _ in range(20):
                    g.step_game(NEUT); seq.append(NEUT)
                    if sj.action in (0x0c400201, 0x0c00023e): break
                if sj.pos[1] < 2680: continue
                for _ in range(n_post):
                    p = steer_to(sj, -150.0, 7140.0, 0, 127.0)
                    g.step_game(p); seq.append(p)
                if enter_clock(seq) and read_u16(g, TTC_OFF) == 2:
                    register(pre182 + seq, f"gp_p{n_pre}_z{z_wait}_d{n_post}")

    ks = sorted(dials.keys())
    print(f"[TTC->TTC RANDOM=2 Ledge Micro-Dial Table] {len(ks)} live-verified 0f-rev-wait slots! ticks={ks}", flush=True)
    for k in ks[:10]:
        print(f"    t={k:3d} ({k%4}m4): dur={dials[k][0]}f (+{dials[k][0]-266}f) tag={dials[k][2]}", flush=True)
    if len(ks) > 10:
        print(f"    ... up to t={ks[-1]} ({ks[-1]%4}m4) dur={dials[ks[-1]][0]}f (+{dials[ks[-1]][0]-266}f)", flush=True)
    return dials


def build_v100_variants(gen, snap94, sl_v100):
    """Build 8+ fast V100 (RR->TTC FAST=1) variants by adding 0..6f dust tweaks on y=2714 ledge (k=233..260),
    where FAST(1) window is 64f wide! Shifts V100 exit RNG freely at +0..+8f cost!"""
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    out = [("base", 633, list(sl_v100))]

    # Find exact frame sl_v100 reaches L14A2 & L14A1!
    C.restore_mutable(gen, g, snap94); sj.refresh_base()
    k_a2 = None; k_a1 = None
    for k, p in enumerate(sl_v100, 1):
        g.step_game(p)
        if k_a2 is None and sj.level == 14 and sj.area == 2: k_a2 = k
        if k_a1 is None and sj.level == 14 and sj.area == 1: k_a1 = k
    v100_course_from_a2 = list(sl_v100[k_a2:])
    print(f"[V100 split] L14A2 at k={k_a2}, L14A1 at k={k_a1}, course_from_a2={len(v100_course_from_a2)}f", flush=True)

    # Snapshot at k=233 (on y=2714 clock ledge in RR->TTC!)
    C.restore_mutable(gen, g, snap94); sj.refresh_base()
    for p in sl_v100[:233]: g.step_game(p)
    snap233 = C.dump_mutable(gen, g)
    seen_exits = set()
    # Record base exit RNG
    C.restore_mutable(gen, g, snap94); sj.refresh_base()
    for p in sl_v100: g.step_game(p)
    seen_exits.add(sj.rng)

    # Try short dust / slow-walk variations from k=233 -> jump into clock at FAST=1 -> replay v100_course_from_a2!
    for w_d in range(0, 16):
        for mag in (35.0, 90.0, 127.0):
            C.restore_mutable(gen, g, snap233); sj.refresh_base()
            seq = list(sl_v100[:233])
            prev_a = False
            # Climb ledge grab if in ledge grab, then w_d frames of dust/walk, then jump in!
            for _ in range(30):
                if sj.action == 0x0c400201 or sj.action == 0x04000440: break
                if sj.action in (0x00020462, 0x00020463):
                    p = GamePad(A_BTN if not prev_a else 0, 0, 0)
                else:
                    p = steer_to(sj, -205.0, 7130.0, 0, 60.0)
                prev_a = (p.button == A_BTN)
                g.step_game(p); seq.append(p)
            for j in range(w_d):
                tx = -120.0 if (j % 6 < 3) else -300.0
                p = steer_to(sj, tx, 7135.0, 0, mag)
                g.step_game(p); seq.append(p)
            prev_a = False
            for _ in range(95):
                if sj.level == 14 and sj.area == 2: break
                if sj.level == 14 or sj.action == 0x00001300:
                    g.step_game(NEUT); seq.append(NEUT); continue
                btn = A_BTN if (sj.pos[2] >= 7140 and sj.action in (0x0c400201, 0x04000440, 0x04000470, 0x04000471) and not prev_a) else 0
                p = steer_to(sj, -205.0, 7450.0, btn, 127.0)
                prev_a = (p.button == A_BTN)
                g.step_game(p); seq.append(p)
            if sj.level == 14 and sj.area == 2 and read_u16(g, TTC_OFF) == 1 and len(seq) <= k_a2 + 12:
                # Replay v100_course_from_a2!
                for p in v100_course_from_a2:
                    g.step_game(p); seq.append(p)
                    if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.action_timer == 2:
                        if (read_sb(g)[13] & 0x04) == 0x04: break
                if sj.level == 6 and sj.area == 2 and (read_sb(g)[13] & 0x04) == 0x04 and sj.rng not in seen_exits:
                    seen_exits.add(sj.rng)
                    out.append((f"v100_w{w_d}_m{int(mag)}", len(seq), seq))
                    if len(out) >= 10:
                        break
        if len(out) >= 10:
            break
    out.sort(key=lambda x: x[1])
    print(f"[V100 fast variants] {len(out)}: {[(nm, ln) for nm, ln, _ in out]}", flush=True)
    return out


def main():
    t0 = time.time()
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)

    ttc_dials = build_ttc2ttc_ledge_dials(gen, us_gen)
    with open(f"{OUT_DIR}/ttc2ttc_random2_dials.json", "w") as f:
        json.dump(
            {
                str(t): {
                    "ticks": t,
                    "dur": dur,
                    "extra_f": dur - 266,
                    "tag": tag,
                    "pads": [[p.button, p.stick_x, p.stick_y] for p in pads],
                }
                for t, (dur, pads, tag) in sorted(ttc_dials.items())
            },
            f,
            separators=(",", ":"),
        )

    _, p101_ref = C.load_m64(f"{OUT_S1}/v101_0x7316_live_verified.m64")
    prefix94 = list(p101_ref[:144414])
    raw_rr = {
        "v095": (load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001), 0x02),
        "v096": (load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64", 142786), 0x08),
        "v097": (load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786), 0x01),
        "v098": (load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647), 0x04),
        "v099": (load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639), 0x10),
    }
    hubs = {k: raw_rr[k][0][:272] for k in ("v096", "v097", "v098", "v099")}
    sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)

    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in prefix94: g.step_game(p)
    snap94 = C.dump_mutable(gen, g)

    v100_variants = build_v100_variants(gen, snap94, sl_v100)
    # Save v100_variants for the builder!
    with open(f"{OUT_DIR}/v100_fast_variants.json", "w") as f:
        json.dump(
            {nm: {"dur": ln, "pads": [[p.button, p.stick_x, p.stick_y] for p in pads]} for nm, ln, pads in v100_variants},
            f,
            separators=(",", ":"),
        )

    def run_rr(name, hk):
        pads, bit = raw_rr[name]
        for p in hubs[hk]: g.step_game(p)
        if name == "v095":
            while sj.level != 15 or read_i16(g, AS_TMR_OFF) < 10:
                g.step_game(NEUT)
            cur = g.read_memory(AS_INIT_OFF, 1)[0]
            for _ in range(max(0, cur - 1)):
                for _ in range(2): g.step_game(GamePad(0, -127, 0))
                for _ in range(2): g.step_game(NEUT)
            for kf in range(60):
                if sj.level == 15 and sj.area == 1 and sj.action == 0x1924: break
                g.step_game(GamePad(A_BTN, 0, 0) if kf == 2 else NEUT)
            tail = pads[43:]
        else:
            tail = pads[272:]
        for p in tail:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
                if (read_sb(g)[14] & bit) == bit: break
        while sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer < 2:
            g.step_game(NEUT)
        return sj.level == 6 and sj.area == 2 and (read_sb(g)[14] & bit) == bit

    def run_v100(vpads):
        for p in vpads:
            g.step_game(p)
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.action_timer == 2:
                if (read_sb(g)[13] & 0x04) == 0x04: break
        return sj.level == 6 and sj.area == 2 and (read_sb(g)[13] & 0x04) == 0x04

    rr_names = ["v095", "v096", "v097", "v098", "v099"]
    hub_keys = ["v097", "v098", "v099", "v096"]
    best_results = {}

    for anchor_name, anchor_rng in [("0x0680_v094_0x88bd", 0x0680), ("0x16c3_v094_0xf620", 0x16C3)]:
        print(f"\n=== Searching 0f-clock-wait Ordering A for Anchor {anchor_name} (rng=0x{anchor_rng:04x}) ===", flush=True)
        ta = time.time()
        best_hit = None
        closest_m3 = None  # Track closest 3m4 in [135..600] even if outside dials!
        tested = 0
        stop_early = False
        for hk2 in ("v097", "v098", "v099", "v096"):
            if stop_early or (time.time() - ta) > 75.0: break
            for perm in itertools.permutations(rr_names):
                if stop_early or (time.time() - ta) > 75.0: break
                C.restore_mutable(gen, g, snap94); sj.refresh_base(); set_rng(sj, anchor_rng)
                ok_p = True
                for nm, hk in ((perm[0], "v097"), (perm[1], "v097"), (perm[2], hk2)):
                    if not run_rr(nm, hk): ok_p = False; break
                if not ok_p: continue
                snap_d3 = C.dump_mutable(gen, g)
                for h3 in ("v097", "v098"):
                    if stop_early or (time.time() - ta) > 75.0: break
                    C.restore_mutable(gen, g, snap_d3); sj.refresh_base()
                    if not run_rr(perm[3], h3): continue
                    snap_d4 = C.dump_mutable(gen, g)
                    for h4 in hub_keys:
                        if stop_early or (time.time() - ta) > 75.0: break
                        C.restore_mutable(gen, g, snap_d4); sj.refresh_base()
                        if not run_rr(perm[4], h4): continue
                        snap_d5 = C.dump_mutable(gen, g)
                        for vnm, vlen, vpads in v100_variants:
                            C.restore_mutable(gen, g, snap_d5); sj.refresh_base()
                            if not run_v100(vpads): continue
                            tested += 1
                            r_ex = sj.rng
                            d = rdist(r_ex, 0x7316)
                            if d % 4 == 3 and 135 <= d <= 600:
                                if closest_m3 is None or d < closest_m3[0]:
                                    closest_m3 = (d, list(perm), ["v097", "v097", hk2, h3, h4], vnm, vlen, f"0x{r_ex:04x}")
                            if d in ttc_dials:
                                dur_h, _, tag_h = ttc_dials[d]
                                extra = (dur_h - 266) + (vlen - 633)
                                cand = {
                                    "extra_f": extra,
                                    "ttc_hub_f": dur_h,
                                    "v100_var": vnm,
                                    "v100_f": vlen,
                                    "ticks": d,
                                    "tag": tag_h,
                                    "v100_exit_rng": f"0x{r_ex:04x}",
                                    "perm": list(perm),
                                    "hubs": ["v097", "v097", hk2, h3, h4],
                                }
                                if best_hit is None or extra < best_hit["extra_f"]:
                                    best_hit = cand
                                    print(
                                        f"  [HIT #{tested} @ {time.time()-ta:.1f}s] extra={extra:+d}f hub={dur_h}f "
                                        f"v100={vnm}({vlen}f) t={d} tag={tag_h} rng=0x{r_ex:04x} perm={list(perm)}",
                                        flush=True,
                                    )
                                    if extra <= 6:
                                        stop_early = True
                                        break
        print(f"  Anchor {anchor_name} done: tested={tested} leaves in {time.time()-ta:.1f}s | best={best_hit} | closest_3m4={closest_m3}", flush=True)
        best_results[anchor_name] = {"best": best_hit, "closest_3m4": closest_m3}

    with open(f"{OUT_DIR}/search_3f_v3_results.json", "w") as f:
        json.dump(best_results, f, indent=2)
    print(f"\nAll done in {time.time()-t0:.1f}s!", flush=True)


if __name__ == "__main__":
    main()
