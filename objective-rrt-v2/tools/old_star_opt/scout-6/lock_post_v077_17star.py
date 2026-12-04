#!/usr/bin/env python3
"""Lock the COMPLETE 17-STAR POST-V077 CHAIN (10/10 arbitrary GT invariant!!):
  V077 exit (L6A2 0x192d [-4693, 2157, 1828], thi=0x47, rng=0xa71d)
    -> V078 (910f, +0f) -> V079 (1191f, +0f)
    -> V080 (chain/v080 -4f! dialed via cheap THI Tiny dust walk or 1 GP directly onto apply_v081_exact.py!)
    -> LIVE V081 (apply_v081_exact.py, 64/64 ALL-GT -> exit 0xfe4e)
    -> UNIVERSAL SL 7/7 + WDW 7/7 TAIL (sl7_wdw7_tail_from_0xfe4e.json, +99f, LIVE V091 +13f!)
    -> L6A2 0x1926 [-659, 1613, -350] thi=0x7f sl=0x7f wdw=0x7f rng=0xd5f4 (which hits @scout-1's V094 0xf620 at +0f dial!!)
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
from apply_v081_exact import dial_v081_exact, get_v081_req_rngs

OUT_DIR = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
TAIL_PATH = OUT_DIR / "sl7_wdw7_tail_from_0xfe4e.json"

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

def steer_to(sj, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return jc.GamePad(
        btn,
        int(max(-127, min(127, round(-mag * math.sin(rel))))),
        int(max(-127, min(127, round(mag * math.cos(rel))))),
    )

def main():
    t0 = time.time()
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); sj = jc.FastState(g, jc.JP)

    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, p78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, p79 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64"))
    _, p79c = jc.load_m64(str(ROOT / "tools/jp_port/chain/v079.m64"))
    _, p80c = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    _, us = jc.load_m64(jc.US_M64)

    for p in p76: g.step_game(p)
    jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", 0xa71d))
    sf_idx = max(1, jc.read_i16(sj.base, jc.JP["gCurrSaveFileNum"])) - 1
    jc.write_bytes(g, jc.JP["gSaveBuffer"] + sf_idx * jc.SAVE_FILE_STRIDE + jc.SAVE_FILE_COURSE_STARS + 12, bytes([0x47]))
    snap_v77_ex = jc.dump_mutable(gen, g)

    seq78 = list(p78[131831 : -1])
    seq79 = list(us[97805 : 97805 + 328]) + list(p79[132742 + 420 :])
    for p in seq78 + seq79: g.step_game(p)
    snap79 = jc.dump_mutable(gen, g)

    # Split chain/v080 into hub (to L13) and course!
    v80c_s = list(p80c[len(p79c):])
    ent80c = None; idle80 = None
    for k, p in enumerate(v80c_s):
        g.step_game(p)
        if idle80 is None and sj.action == 0x0c400201: idle80 = k + 1
        if ent80c is None and sj.level == 13: ent80c = k; break
    print(f"chain/v080 split: idle@{idle80}, L13@{ent80c}, course={len(v80c_s)-ent80c}f (total={len(v80c_s)}f, -4f vs US 1630f!)", flush=True)
    v80c_hub = v80c_s[:ent80c]
    v80c_course = v80c_s[ent80c:]

    # Generate rich THI Tiny walks from snap79 (0..2 GP + side-steps/skids/dives!)
    jc.restore_mutable(gen, g, snap79); sj.refresh_base()
    pre_idle = v80c_hub[:idle80]
    for p in pre_idle: g.step_game(p)
    snap_idle = jc.dump_mutable(gen, g)
    iy = float(sj.pos[1])
    N = jc.GamePad(0, 0, 0)
    gp_seq = [jc.GamePad(jc.A_BTN, 0, 0), jc.GamePad(jc.Z_TRIG, 0, 0)] + [N]*44

    # Collect walks by distinct dt at L13 entry!
    r0 = RNG_IDX[0x7dd8]
    walks = {0: (0, list(v80c_hub))}
    wps = [
        (-4693, 1945), (-4600, 1828), (-4785, 1828), (-4560, 1770), (-4825, 1770),
        (-4630, 1740), (-4755, 1740), (-4693, 1720), (-4615, 1880), (-4770, 1880),
        (-4655, 1790), (-4730, 1790),
    ]
    for n_gp in (0, 1, 2):
        pref = gp_seq * n_gp
        for wx, wz in wps:
            for d1 in range(0, 32, 2):
                for skid, dive in [(0, -1), (4, -1), (8, -1), (0, max(0, d1-3))]:
                    if d1 == 0 and (skid > 0 or dive >= 0): continue
                    jc.restore_mutable(gen, g, snap_idle); sj.refresh_base()
                    seq = []
                    for p in pref: g.step_game(p); seq.append(p)
                    for k0 in range(d1):
                        b0 = jc.B_BTN if k0 == dive else 0
                        p = steer_to(sj, wx, wz, btn=b0); g.step_game(p); seq.append(p)
                    for _ in range(skid):
                        p = steer_to(sj, -4693.0, 1700.0); g.step_game(p); seq.append(p)
                    entered = False; lj_phase = 0
                    for kf in range(145):
                        if sj.level == 13: entered = True; break
                        if sj.action == 0x1300: p = N
                        elif lj_phase == 0:
                            if sj.pos[2] > 1920.0 and abs(sj.pos[0] + 4686.0) < 95.0 and sj.pos[1] <= iy + 2.0 and sj.fvel > 12.0:
                                p = steer_to(sj, -4680.0, 3150.0, btn=jc.Z_TRIG); lj_phase = 1
                            else:
                                tx = -4686.0 if sj.pos[2] < 1940.0 else -4680.0
                                tz = 2100.0 if sj.pos[2] < 1920.0 else 3150.0
                                p = steer_to(sj, tx, tz, btn=0)
                        elif lj_phase <= 8:
                            p = steer_to(sj, -4680.0, 3150.0, btn=jc.A_BTN); lj_phase += 1
                        else:
                            p = steer_to(sj, -4680.0, 3150.0, btn=0)
                        g.step_game(p); seq.append(p)
                    if not entered: continue
                    hub = pre_idle + seq[:-1]
                    ef = len(hub) - len(v80c_hub)
                    if ef > 110: continue
                    dt = (RNG_IDX[int(sj.rng)] - r0) % N_RNG
                    if dt not in walks or ef < walks[dt][0]:
                        walks[dt] = (ef, hub)

    print(f"Generated {len(walks)} distinct-dt THI Tiny walks for chain/v080 in {time.time()-t0:.1f}s!", flush=True)

    # Test ALL walks on chain/v080_course and check if V080 exit hits ANY of apply_v081_exact.py's 15 slots!
    v81_reqs = {r: (t, ef, btot) for r, t, ef, btot in get_v081_req_rngs()}
    best = None  # (tot_delta, seq80, req_rng, hub_ef, v80_ef)
    exits = []
    for dt, (ef, hub) in sorted(walks.items(), key=lambda kv: (kv[1][0], kv[0])):
        jc.restore_mutable(gen, g, snap79); sj.refresh_base()
        s80 = hub + v80c_course
        for p in s80: g.step_game(p)
        if not ((sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d):
            continue
        r = int(sj.rng)
        exits.append((ef, hex(r), RNG_IDX[r]))
        # Check lead in (-2, -1, 0, 1) to match apply_v081_exact's exact L6A2 0x192d y=2153 at=0 frame!
        for lead in (-2, -1, 0, 1):
            cand80 = s80[:len(s80)+lead] if lead < 0 else (s80 + [N]*lead)
            jc.restore_mutable(gen, g, snap79); sj.refresh_base()
            for p in cand80: g.step_game(p)
            if not ((sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d):
                continue
            rr = int(sj.rng)
            if rr in v81_reqs:
                res = dial_v081_exact(rr, int(sj.gt))
                if res is None: continue
                pos0 = [round(x, 1) for x in sj.pos]; at0 = int(sj.action_timer)
                for pt in res["pads"]: g.step_game(jc.GamePad(*pt))
                ok81 = (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50)
                if ok81:
                    tot_d = (len(cand80) - 1630) + res["hub_extra_f"]
                    if best is None or tot_d < best[0]:
                        best = (tot_d, cand80, rr, res["hub_extra_f"], ef)
                        print(f"  [LIVE-VERIFIED V080->V081 HIT!!] v80_ef={ef:+d}f lead={lead} (dur={len(cand80)}f, {len(cand80)-1630:+d}f) -> req={rr:#06x} (IDX={RNG_IDX[rr]}, v81_hub_ef=+{res['hub_extra_f']}f, v81_exit={sj.rng:#06x}) => net={tot_d:+d}f!!", flush=True)

    print(f"V080 passing exits ({len(exits)}): {sorted(exits, key=lambda x: abs(x[2]-47200))[:12]}", flush=True)

    if best is not None:
        tot_d, best80, r80, hub_ef, v80_ef = best
        tail = json.loads(TAIL_PATH.read_text())
        gt_ok = 0; end_rngs = set()
        for dgt in [0, 1, 7, 19, 31, 63, 127, 509, 2048, 10000]:
            jc.restore_mutable(gen, g, snap_v77_ex); sj.refresh_base()
            jc.write_bytes(g, jc.JP["gGlobalTimer"], struct.pack("<I", (int(sj.gt) + dgt) & 0xFFFFFFFF))
            for p in seq78 + seq79 + best80: g.step_game(p)
            res81 = dial_v081_exact(int(sj.rng), int(sj.gt))
            if res81 is None: continue
            for pt in res81["pads"]: g.step_game(jc.GamePad(*pt))
            for pt in tail["pads"]: g.step_game(jc.GamePad(*pt))
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.course_stars[12] == 0x7F and sj.course_stars[9] == 0x7F and sj.course_stars[10] == 0x7F:
                gt_ok += 1; end_rngs.add(f"0x{sj.rng:04x}")
        out_path = OUT_DIR / "post_v077_to_v092_from_0xa71d.json"
        full_17_base = tot_d + 10 + tail["delta_vs_us_f"]
        out_path.write_text(json.dumps({
            "start_req": "L6A2 0x192d [-4693, 2157, 1828] thi=0x47 rng=0xa71d (US V077 exit!)",
            "v080_dur": len(best80),
            "v080_delta_vs_us_f": len(best80) - 1630,
            "v081_req_rng": f"0x{r80:04x}",
            "v081_hub_ef": hub_ef,
            "v080_plus_v081_hub_delta_f": tot_d,
            "total_17star_base_delta_excl_gtwait_f": full_17_base,
            "gt_invariance": f"{gt_ok}/10",
            "exit_rngs": sorted(end_rngs),
            "seq78_pads": [(p.button, p.stick_x, p.stick_y) for p in seq78],
            "seq79_pads": [(p.button, p.stick_x, p.stick_y) for p in seq79],
            "seq80_pads": [(p.button, p.stick_x, p.stick_y) for p in best80],
        }))
        print(f"\n=== 17-STAR POST-V077 CHAIN LOCKED in {time.time()-t0:.1f}s!! ===", flush=True)
        print(f"  V078(910,+0f) -> V079(1191,+0f) -> V080({len(best80)}f,{len(best80)-1630:+d}f) -> V081(req={r80:#06x},hub_ef=+{hub_ef}f) -> SL 7/7 + WDW 7/7 (+99f)", flush=True)
        print(f"  TOTAL 17-STAR BASE DELTA (excl. V081 gt_wait): {full_17_base:+d}f!! | GT={gt_ok}/10 | exit={sorted(end_rngs)} -> {out_path}", flush=True)

if __name__ == "__main__":
    main()
