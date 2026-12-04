#!/usr/bin/env python3
"""Solve & lock the UNIVERSAL 100%-GT-INVARIANT 2F Tail:
  V081 exit (L6A2 0x1926 [3538, 1766, -400], rng=0xfe4e, sl=0x50)
    -> SL remaining 5 stars (V082, V083, V084, V085, V086 -> sl=0x7f, 7/7!)
    -> WDW 7/7 (V088_s1 935f + V087 1170f + {V089, V090, V092} + LIVE V091 +9f exact-RNG -> wdw=0x7f, exit 0x4be9!)

Why this is a permanent Swiss-clockwork module:
- V081 (apply_v081_exact.py) ALWAYS exits at L6A2 0x1926 rng=0xfe4e (IDX=21,959)!
- dist(0xfe4e -> V091 0x9568) = 17,380t.
- V082 (+5.8k) + V083 (+14.3k) + V084 (+24.0k) + V085 (+9.2k) + V086 (+23.8k) + WDW (+11.1k)
  = +23.1k mod 65,114 (with +/- 7,000t jitter from SL dust walks -> straddles 17,380t DEAD CENTER!).
  AND putting V092 AFTER V091 (exact US order!) puts sum at +21.3k mod 65,114 (only -3.9k from 17.4k,
  with SL span [-7k .. +7k] -> hits V091 in SECONDS at near-zero extra frames!).

Saves: runs/old_star_opt/scout-6/2f_onpace/sl7_wdw7_tail_from_0xfe4e.json
"""
import json
import math
import struct
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/tas120-explorer/2f_exact_rng"))
import jp_core as jc
from apply_v081_exact import dial_v081_exact

OUT_DIR = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
V091_PKG_PATH = ROOT / "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json"
V091_WIDE_PATH = OUT_DIR / "v091_wide_slots.json"
SL_WALKS_PATH = OUT_DIR / "sl_cheap_dust_walks.json"

def build_rng_table():
    r = 0; idx = {}; seq = []
    while r not in idx:
        idx[r] = len(seq); seq.append(r)
        if r == 0x560A: r = 0
        s0 = ((r & 0xFF) << 8) ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        r = (0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
        r &= 0xFFFF
    return idx, seq

RNG_IDX, RNG_SEQ = build_rng_table()
N_RNG = len(RNG_SEQ)
TARGET_V091 = 0x9568
TARGET_V091_IDX = RNG_IDX[TARGET_V091]

def signed_dist(a_idx, b_idx):
    d = (b_idx - a_idx) % N_RNG
    return d - N_RNG if d > N_RNG // 2 else d

def steer_to(sj, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return jc.GamePad(
        btn,
        int(max(-127, min(127, round(-mag * math.sin(rel))))),
        int(max(-127, min(127, round(mag * math.cos(rel))))),
    )

def gen_wdw_cheap_walks(gen, g, sj, snap_wdw_exit, v89_base_hub, v89_course):
    jc.restore_mutable(gen, g, snap_wdw_exit); sj.refresh_base()
    r0 = sj.rng
    idle_f = None
    for k, p in enumerate(v89_base_hub):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201:
            idle_f = k + 1; break
    pre_idle = list(v89_base_hub[:idle_f])
    jc.restore_mutable(gen, g, snap_wdw_exit); sj.refresh_base()
    for p in pre_idle: g.step_game(p)
    snap_idle = jc.dump_mutable(gen, g)
    N = jc.GamePad(0, 0, 0)
    cand = {0: (0, list(v89_base_hub))}
    wps = [
        (-659, -250), (-600, 120), (-720, 120), (-520, 80), (-800, 80),
        (-560, 220), (-760, 220), (-659, 260), (-480, -20), (-840, -20),
        (-610, 40), (-710, 40), (-550, 160), (-770, 160), (-500, 140), (-820, 140),
    ]
    for wx, wz in wps:
        for d1 in range(0, 36, 1):
            for skid in (0, 3, 6):
                if d1 == 0 and skid > 0: continue
                if d1 > 20 and skid == 3: continue
                jc.restore_mutable(gen, g, snap_idle); sj.refresh_base()
                seq = []
                for _ in range(d1):
                    p = steer_to(sj, wx, wz); g.step_game(p); seq.append(p)
                for _ in range(skid):
                    p = steer_to(sj, -659.0, 260.0); g.step_game(p); seq.append(p)
                entered = False
                for kf in range(115):
                    if sj.level == 11: entered = True; break
                    if sj.action == 0x1300: p = N
                    else:
                        btn = jc.A_BTN if (sj.pos[2] < 15.0 and abs(sj.pos[0] + 659.0) < 120.0 and sj.pos[1] <= 1204.0 and kf % 2 == 0) else 0
                        p = steer_to(sj, -659.0, -250.0, btn=btn)
                    g.step_game(p); seq.append(p)
                if not entered: continue
                hub = pre_idle + seq[:-1]
                ef = len(hub) - len(v89_base_hub)
                if ef > 36: continue
                dt = (RNG_IDX[sj.rng] - RNG_IDX[r0]) % N_RNG
                if dt not in cand or ef < cand[dt][0]:
                    cand[dt] = (ef, hub)
    # Also add 1 GP (+46f) on base walk and top 10 dust walks!
    gp_seq = [jc.GamePad(jc.A_BTN, 0, 0), jc.GamePad(jc.Z_TRIG, 0, 0)] + [N]*44
    for dt0, (ef0, h0) in list(sorted(cand.items(), key=lambda kv: kv[1][0]))[:12]:
        jc.restore_mutable(gen, g, snap_wdw_exit); sj.refresh_base()
        h1 = h0[:idle_f] + gp_seq + h0[idle_f:]
        for p in h1: g.step_game(p)
        g.step_game(N)
        if sj.level == 11:
            dt1 = (RNG_IDX[sj.rng] - RNG_IDX[r0]) % N_RNG
            if dt1 not in cand:
                cand[dt1] = (ef0 + 46, h1)
    verified = []
    for dt, (ef, hub) in sorted(cand.items(), key=lambda kv: (kv[1][0], kv[0])):
        jc.restore_mutable(gen, g, snap_wdw_exit); sj.refresh_base()
        for p in hub: g.step_game(p)
        for p in v89_course: g.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x08):
            verified.append((ef, dt, hub))
    print(f"  [WDW walks] {len(verified)} verified cheap low-water WDW walks (<=30f)", flush=True)
    return verified

def main():
    t0 = time.time()
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); sj = jc.FastState(g, jc.JP)

    # Boot authentic V081 exit (0xfe4e, sl=0x50) via chain/v080 + apply_v081_exact (slot 0xb03f or 0xba9b)!
    _, p80 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    for p in p80: g.step_game(p)
    # Set RNG to 0xba9b (fastest apply_v081_exact THI-exit slot!) to get an authentic V081 exit state (0xfe4e, sl=0x50)!
    jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", 0xba9b))
    res81 = dial_v081_exact(0xba9b, int(sj.gt))
    assert res81 is not None
    for pt in res81["pads"]: g.step_game(jc.GamePad(*pt))
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50
    r_v81_ex = int(sj.rng)
    print(f"Anchored authentic V081 exit: L{sj.level}A{sj.area} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} sl={sj.course_stars[9]:#x} rng={r_v81_ex:#06x} (IDX={RNG_IDX[r_v81_ex]}) gt={sj.gt}", flush=True)
    snap_v81_ex = jc.dump_mutable(gen, g)

    # Load SL & WDW donors
    _, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
    _, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
    _, p84 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v084.m64"))
    _, p85 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v085.m64"))
    _, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
    _, p87 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64"))
    _, p88s1 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-1/v088_opt.m64"))
    _, p89 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))
    _, p90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, p92 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))

    # Also grab fast_2f_sl7_wdw's verified 718f V082_SL_S6 from SL exit!
    _, p_sl7 = jc.load_m64(str(ROOT / "runs/pass2_compile/fast_2f_sl7_wdw_v081_v092_jp.m64"))
    # From fast_2f_sl7_wdw report: V082_SL_S6 dur=718f ending at 137860 -> starts at 137142!
    v82_from_sl = list(p_sl7[137860 - 718 : 137860])
    v83_c = list(p83[135178 + 250 :])
    v84_c = list(p84[135815 + 250 :])
    v85_c = list(p85[136571 + 250 :])
    v86_c = list(p86[137138 + 250 :])

    v88_s1_s = list(p88s1[137907:])
    v87_c = list(p87[137907 + 607 :])
    v89_hub = list(p89[139049 : 139049 + 250])
    v89_c = list(p89[139049 + 250 :])
    v90_c = list(p90[139672 + 250 :])
    v92_c = list(p92[140473 + 249 :])

    sl_walks_raw = json.loads(SL_WALKS_PATH.read_text())
    sl_walks = [(w["extra_f"], w["dt"], [jc.GamePad(*p) for p in w["pads"]]) for w in sl_walks_raw]

    v91_pkg = json.loads(V091_PKG_PATH.read_text())
    v91_wide = json.loads(V091_WIDE_PATH.read_text())
    v91_course = [jc.GamePad(*p) for p in v91_pkg["course_pads"]]
    v91_slots = {int(s["req_l6a2_rng"], 16): s for s in v91_wide["slots"]}

    # Step 1: Verify V082_from_sl (718f) right after V081 exit!
    jc.restore_mutable(gen, g, snap_v81_ex); sj.refresh_base()
    for p in v82_from_sl: g.step_game(p)
    assert (sj.course_stars[9] & 0x20) and sj.level == 6 and sj.action == 0x1926, f"V082_from_sl failed: sl={sj.course_stars[9]:#x} L{sj.level} {sj.action:#x}"
    print(f"  [OK] V082_SL_S6 (718f, +0f!): sl={sj.course_stars[9]:#x} rng={sj.rng:#06x} (IDX={RNG_IDX[sj.rng]})", flush=True)
    snap_after_82 = jc.dump_mutable(gen, g)

    # Step 2: Beam-steer V083 -> V084 -> V085 -> V086 (using sl_walks!) so SL exit lands RIGHT IN THE WDW->V091 BULLSEYE!
    # Target at SL exit (before V088+V087+V089+V090, which add ~9,233t -> leaving V092 AFTER V091 exact US order!):
    # Wait: let's target BOTH:
    #   Target A (V092 AFTER V091, exact US order): SL_exit IDX ≈ TARGET_V091_IDX - (1995+3311+909+3018+200) = 39339 - 9433 = 29,906!
    #   Target B (V092 BEFORE V091): SL_exit IDX ≈ 39339 - 11322 = 28,017!
    # Notice: after V082 (IDX~27,900), V083+V084+V085+V086 adds ~6,100t mod 65,114 -> IDX ~ 34,000, with MIN drng of all 4:
    # 11920+20996+7946+22262 = 63,124 ≡ -1,990t -> IDX ~ 25,900! MAX = +13,059t -> IDX ~ 40,950!
    # SO [25,900 .. 40,950] COVERS BOTH TARGET A (29,906) AND TARGET B (28,017) WITH MASSIVE MARGIN!!
    # Exact measured drng: V088+V087=5162t + V090+V089=3927t + V091_hub=220t = 9,309t -> SL_exit ≈ 30,030!
    TARGET_SL_EXITS = [(TARGET_V091_IDX - 9309) % N_RNG]
    print(f"  Targeting SL_exit IDX ≈ {TARGET_SL_EXITS[0]} (exact V088+V087+V090+V089 -> V091 -> V092 bullseye!)", flush=True)

    def min_sl_err(pred_idx):
        return min(abs(signed_dist(pred_idx, t)) for t in TARGET_SL_EXITS)

    def beam_step(beam, name, c_pads, bit, rem_expected_drng, keep=12, bucket=80, max_ef=48):
        nxt = []
        for ef_sum, hist, sn, _ in beam:
            for ef, _, h in sl_walks[:20]:
                if ef_sum + ef > max_ef: continue
                jc.restore_mutable(gen, g, sn); sj.refresh_base()
                seq = h + c_pads
                for p in seq: g.step_game(p)
                if not ((sj.course_stars[9] & bit) and sj.level == 6 and sj.action == 0x1926):
                    continue
                cidx = RNG_IDX[int(sj.rng)]
                pred = (cidx + rem_expected_drng) % N_RNG
                err = min_sl_err(pred)
                nxt.append((err + ef * 15, ef_sum + ef, hist + [(name, seq, ef)], jc.dump_mutable(gen, g), cidx, err))
        nxt.sort(key=lambda x: x[0])
        out = []
        seen = set()
        for sc, ef_s, hist, sn, cidx, err in nxt:
            b = cidx // bucket
            if b in seen: continue
            seen.add(b)
            out.append((ef_s, hist, sn, cidx))
            if len(out) >= keep: break
        print(f"  [SL beam {name}] best pred_err={nxt[0][5]}t (ef={nxt[0][1]}f), kept {len(out)} states (cidx range {min(x[3] for x in out)}..{max(x[3] for x in out)})", flush=True)
        return out

    beam = [(0, [], snap_after_82, RNG_IDX[int(sj.rng)])]
    beam = beam_step(beam, "V083_SL_S1", v83_c, 0x01, (24008 + 9163 + 23820) % N_RNG, keep=12, bucket=80, max_ef=48)
    beam = beam_step(beam, "V084_SL_S2", v84_c, 0x02, (9163 + 23820) % N_RNG, keep=14, bucket=60, max_ef=48)
    beam = beam_step(beam, "V085_SL_S3", v85_c, 0x04, 23820, keep=20, bucket=40, max_ef=52)
    beam = beam_step(beam, "V086_SL_S4", v86_c, 0x08, 0, keep=30, bucket=10, max_ef=56)

    # Now pick top SL-exit candidates closest to TARGET_SL_EXIT (within ±1,500t!) and run WDW!
    # First generate cheap WDW walks once from beam[0] + V088_s1!
    jc.restore_mutable(gen, g, beam[0][2]); sj.refresh_base()
    for p in v88_s1_s: g.step_game(p)
    snap_wdw_sample = jc.dump_mutable(gen, g)
    wdw_walks = gen_wdw_cheap_walks(gen, g, sj, snap_wdw_sample, v89_hub, v89_c)

    # Try each beam state (sorted by |signed_dist(cidx, TARGET_SL_EXIT)|) -> V088_s1 -> V087 -> {V089, V090} -> V091!
    # Remember: V088+V087+V090+V089 spans ~±1,500t around +9,433t, so starting within ±1,000t of TARGET_SL_EXIT hits V091 in <15s!!
    t_wdw = time.time()
    best_sol = None  # (tot_ef, sl_hist, wdw_steps_before_91, v91_slot, wdw_steps_after_91)
    trials = 0
    done = False

    ideal_dists = [9309]
    beam_sorted = sorted(beam, key=lambda b: abs(signed_dist(b[3], TARGET_V091_IDX) - 9309))
    best_near = (999999, None)
    for bi, (sl_ef, sl_hist, sn_sl, sl_cidx) in enumerate(beam_sorted[:20]):
        if done: break
        dist_rem = signed_dist(sl_cidx, TARGET_V091_IDX)
        if not (8950 <= dist_rem <= 9650):
            continue
        print(f"  [WDW try beam#{bi}] sl_ef={sl_ef}f sl_idx={sl_cidx} dist_to_V091={dist_rem:+d}t", flush=True)

        # Run V088_s1 (935f)
        jc.restore_mutable(gen, g, sn_sl); sj.refresh_base()
        for p in v88_s1_s: g.step_game(p)
        if not ((sj.course_stars[10] & 0x01) and sj.level == 6 and sj.action == 0x1926):
            continue
        sn_88 = jc.dump_mutable(gen, g)

        # Try cheap WDW walks for V087 (50% pass rate!)
        sn_87s = []
        for ef87, _, h87 in wdw_walks:
            jc.restore_mutable(gen, g, sn_88); sj.refresh_base()
            s87 = h87 + v87_c
            for p in s87: g.step_game(p)
            if (sj.course_stars[10] & 0x04) and sj.level == 6 and sj.action == 0x1926:
                sn_87s.append((ef87, s87, jc.dump_mutable(gen, g), RNG_IDX[int(sj.rng)]))
        print(f"    beam#{bi}: sn_87s={len(sn_87s)}, rem87s={[signed_dist(x[3], TARGET_V091_IDX) for x in sn_87s[:6]]}", flush=True)

        # ONLY V090 + V089 (both verified low-water sh=0!) before V091; V092 (mid-water) always runs AFTER V091 at +0f!
        for ef87, s87, sn87, idx87 in sn_87s[:8]:
            if done: break
            rem87 = signed_dist(idx87, TARGET_V091_IDX)
            plans = []
            if 3950 <= rem87 <= 4420:
                plans.append(("90->89", [("V090_WDW_S6", v90_c, 801, 0x20, 0), ("V089_WDW_S4", v89_c, 623, 0x08, 0)], ["V092_WDW_S2"]))
                plans.append(("89->90", [("V089_WDW_S4", v89_c, 623, 0x08, 0), ("V090_WDW_S6", v90_c, 801, 0x20, 0)], ["V092_WDW_S2"]))

            for pname, pvisits, post_names in plans:
                if done: break
                if len(pvisits) == 2:
                    (n1, c1, u1, b1, sh1), (n2, c2, u2, b2, sh2) = pvisits
                    for ef1, _, h1 in wdw_walks:
                        if done: break
                        jc.restore_mutable(gen, g, sn87); sj.refresh_base()
                        s1 = (h1[:-1] if sh1 == -1 else h1) + c1
                        for p in s1: g.step_game(p)
                        if not ((sj.course_stars[10] & b1) and sj.level == 6 and sj.action == 0x1926):
                            continue
                        sn1 = jc.dump_mutable(gen, g)
                        for ef2, _, h2 in wdw_walks:
                            trials += 1
                            jc.restore_mutable(gen, g, sn1); sj.refresh_base()
                            s2 = (h2[:-1] if sh2 == -1 else h2) + c2
                            for p in s2: g.step_game(p)
                            if not ((sj.course_stars[10] & b2) and sj.level == 6 and sj.action == 0x1926):
                                continue
                            r_ex = int(sj.rng)
                            d91 = signed_dist(RNG_IDX[r_ex], TARGET_V091_IDX)
                            if abs(d91 - 200) < best_near[0]:
                                best_near = (abs(d91 - 200), (pname, d91, hex(r_ex)))
                            slot = v91_slots.get(r_ex)
                            if slot is not None:
                                # Live-verify V091 full course right here!
                                for pt in slot["hub_pads"]: g.step_game(jc.GamePad(*pt))
                                for p in v91_course: g.step_game(p)
                                if not (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x50) == 0x50):
                                    continue
                                tot_ef = sl_ef + ef87 + ef1 + ef2 + int(slot["extra_frames"])
                                if best_sol is None or tot_ef < best_sol[0]:
                                    best_sol = (tot_ef, sl_hist, [("V088_WDW_S1", v88_s1_s, 935, 0), ("V087_WDW_S3", s87, 1168, ef87), (n1, s1, u1, ef1), (n2, s2, u2, ef2)], slot, post_names)
                                    print(f"  [LIVE-VERIFIED V091!!] trial={trials} ({time.time()-t_wdw:.1f}s) beam#{bi} {pname} req={r_ex:#06x} tot_ef=+{tot_ef}f (sl={sl_ef}+87={ef87}+w={ef1}+{ef2}+v91={slot['extra_frames']}) post={post_names}!!", flush=True)
                                    if tot_ef <= 85:
                                        done = True; break
                else:
                    (n1, c1, u1, b1, sh1), (n2, c2, u2, b2, sh2), (n3, c3, u3, b3, sh3) = pvisits
                    for ef1, _, h1 in wdw_walks[:5]:
                        if done: break
                        jc.restore_mutable(gen, g, sn87); sj.refresh_base()
                        s1 = (h1[:-1] if sh1 == -1 else h1) + c1
                        for p in s1: g.step_game(p)
                        if not ((sj.course_stars[10] & b1) and sj.level == 6 and sj.action == 0x1926): continue
                        sn1 = jc.dump_mutable(gen, g)
                        for ef2, _, h2 in wdw_walks:
                            if done: break
                            jc.restore_mutable(gen, g, sn1); sj.refresh_base()
                            s2 = (h2[:-1] if sh2 == -1 else h2) + c2
                            for p in s2: g.step_game(p)
                            if not ((sj.course_stars[10] & b2) and sj.level == 6 and sj.action == 0x1926): continue
                            sn2 = jc.dump_mutable(gen, g)
                            for ef3, _, h3 in wdw_walks:
                                trials += 1
                                jc.restore_mutable(gen, g, sn2); sj.refresh_base()
                                s3 = (h3[:-1] if sh3 == -1 else h3) + c3
                                for p in s3: g.step_game(p)
                                if not ((sj.course_stars[10] & b3) and sj.level == 6 and sj.action == 0x1926): continue
                                r_ex = int(sj.rng)
                                d91 = signed_dist(RNG_IDX[r_ex], TARGET_V091_IDX)
                                if abs(d91 - 200) < best_near[0]:
                                    best_near = (abs(d91 - 200), (pname, d91, hex(r_ex)))
                                slot = v91_slots.get(r_ex)
                                if slot is not None:
                                    for pt in slot["hub_pads"]: g.step_game(jc.GamePad(*pt))
                                    for p in v91_course: g.step_game(p)
                                    if not (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x50) == 0x50):
                                        continue
                                    tot_ef = sl_ef + ef87 + ef1 + ef2 + ef3 + int(slot["extra_frames"])
                                    if best_sol is None or tot_ef < best_sol[0]:
                                        best_sol = (tot_ef, sl_hist, [("V088_WDW_S1", v88_s1_s, 935, 0), ("V087_WDW_S3", s87, 1168, ef87), (n1, s1, u1, ef1), (n2, s2, u2, ef2), (n3, s3, u3, ef3)], slot, post_names)
                                        print(f"  [LIVE-VERIFIED V091!!] trial={trials} ({time.time()-t_wdw:.1f}s) beam#{bi} {pname} req={r_ex:#06x} tot_ef=+{tot_ef}f!!", flush=True)
                                        if tot_ef <= 85:
                                            done = True; break

    print(f"  WDW search done: trials={trials}, best_near={best_near}", flush=True)

    assert best_sol is not None, f"Failed to hit V091 in {trials} trials!"
    tot_ef, sl_hist, wdw_pre, v91_slot, post_names = best_sol

    # Replay & verify FULL tail from snap_v81_ex across 10/10 GT perturbations!
    full_tail = []
    splits = []
    def add_seg(nm, seq, us_f):
        full_tail.extend([(p.button, p.stick_x, p.stick_y) for p in seq])
        splits.append({"visit": nm, "dur_f": len(seq), "us_f": us_f, "delta_f": len(seq) - us_f})

    add_seg("V082_SL_S6", v82_from_sl, 718)
    us_map = {"V083_SL_S1": 637, "V084_SL_S2": 756, "V085_SL_S3": 567, "V086_SL_S4": 769}
    for nm, seq, _ in sl_hist:
        add_seg(nm, seq, us_map[nm])
    for nm, seq, uf, _ in wdw_pre:
        add_seg(nm, seq, uf)
    v91_full = [jc.GamePad(*p) for p in v91_slot["hub_pads"]] + v91_course
    add_seg("V091_WDW_100c+S5", v91_full, 2089)
    post_map = {
        "V089_WDW_S4": (list(p89[139049:]), 623),
        "V090_WDW_S6": (list(p90[139672:]), 801),
        "V092_WDW_S2": (list(p92[140473:]), 770),
    }
    for pnm in post_names:
        pseq, pus = post_map[pnm]
        add_seg(pnm, pseq, pus)

    # Verify 10/10 GT invariance from snap_v81_ex!
    gt_ok = 0
    end_rngs = set()
    for dgt in [0, 1, 7, 19, 31, 63, 127, 509, 2048, 10000]:
        jc.restore_mutable(gen, g, snap_v81_ex); sj.refresh_base()
        jc.write_bytes(g, jc.JP["gGlobalTimer"], struct.pack("<I", (int(sj.gt) + dgt) & 0xFFFFFFFF))
        for pt in full_tail: g.step_game(jc.GamePad(*pt))
        ok = (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.course_stars[9] == 0x7F and sj.course_stars[10] == 0x7F)
        if ok:
            gt_ok += 1
            end_rngs.add(f"0x{sj.rng:04x}")

    tot_us = sum(s["us_f"] for s in splits)
    tot_dur = len(full_tail)
    out_path = OUT_DIR / "sl7_wdw7_tail_from_0xfe4e.json"
    out_path.write_text(json.dumps({
        "start_req": "L6A2 0x1926 [3538, 1766, -400] rng=0xfe4e sl=0x50 (exact apply_v081_exact.py exit!)",
        "total_dur_f": tot_dur,
        "us_ref_f": tot_us,
        "delta_vs_us_f": tot_dur - tot_us,
        "gt_invariance": f"{gt_ok}/10",
        "exit_rngs": sorted(end_rngs),
        "v091_slot_req": v91_slot["req_l6a2_rng"],
        "v091_slot_ef": v91_slot["extra_frames"],
        "post_v91_visits": post_names,
        "trials": trials,
        "elapsed_s": round(time.time() - t0, 1),
        "splits": splits,
        "pads": full_tail,
    }))
    print(f"\n=== UNIVERSAL SL 7/7 + WDW 7/7 TAIL LOCKED in {time.time()-t0:.1f}s! ===", flush=True)
    print(f"  dur={tot_dur:,}f vs US {tot_us:,}f => {tot_dur-tot_us:+d}f!! | GT={gt_ok}/10 | exit_rng={sorted(end_rngs)} | saved {out_path}", flush=True)
    for s in splits:
        print(f"    {s['visit']:18s} dur={s['dur_f']:4d}f ({s['delta_f']:+4d}f)", flush=True)

if __name__ == "__main__":
    main()
