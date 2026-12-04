#!/usr/bin/env python3
"""Polish V080 in post_v077_to_v092_from_0xa71d.json: dense 0-GP sweep of chain/v080 (ef <= +40f)
to hit apply_v081_exact.py's 15 THI-exit slots (0xba9b +26f, 0xca69 +48f, etc.) at -20..+20f instead of +71f!
Only overwrites post_v077_to_v092_from_0xa71d.json if strictly faster AND 10/10 GT verified with exit 0xd5f4!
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
OUT_PATH = OUT_DIR / "post_v077_to_v092_from_0xa71d.json"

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
    cur_best_d = json.loads(OUT_PATH.read_text())["v080_plus_v081_hub_delta_f"]
    print(f"Current locked V080+V081_hub delta: {cur_best_d:+d}f. Sweeping dense 0-GP THI Tiny walks...", flush=True)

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

    v80c_s = list(p80c[len(p79c):])
    v80c_hub = v80c_s[:298]
    v80c_course = v80c_s[298:]
    pre_idle = v80c_hub[:148]
    for p in pre_idle: g.step_game(p)
    snap_idle = jc.dump_mutable(gen, g)
    iy = float(sj.pos[1])
    N = jc.GamePad(0, 0, 0)
    r0 = RNG_IDX[0x7dd8]

    walks = {}
    # Dense 0-GP sweep with 24 waypoints, d1=0..44, skids=(0,2,4,6,8), dives!
    wps = [
        (-4693, 1945), (-4600, 1828), (-4785, 1828), (-4560, 1770), (-4825, 1770),
        (-4630, 1740), (-4755, 1740), (-4693, 1720), (-4615, 1880), (-4770, 1880),
        (-4655, 1790), (-4730, 1790), (-4580, 1860), (-4805, 1860), (-4640, 1920),
        (-4745, 1920), (-4670, 1710), (-4715, 1710), (-4540, 1810), (-4845, 1810),
    ]
    for wx, wz in wps:
        if time.time() - t0 > 20.0: break
        for d1 in range(0, 42, 2):
            for skid, dive in [(0, -1), (3, -1), (6, -1), (9, -1), (0, max(0, d1-4))]:
                if d1 == 0 and (skid > 0 or dive >= 0): continue
                jc.restore_mutable(gen, g, snap_idle); sj.refresh_base()
                seq = []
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
                if ef > 50: continue
                dt = (RNG_IDX[int(sj.rng)] - r0) % N_RNG
                if dt not in walks or ef < walks[dt][0]:
                    walks[dt] = (ef, hub)

    print(f"Generated {len(walks)} distinct-dt 0-GP THI Tiny walks in {time.time()-t0:.1f}s!", flush=True)
    v81_reqs = {r: (t, ef, btot) for r, t, ef, btot in get_v081_req_rngs()}
    best = None
    for dt, (ef, hub) in sorted(walks.items(), key=lambda kv: (kv[1][0], kv[0])):
        jc.restore_mutable(gen, g, snap79); sj.refresh_base()
        s80 = hub + v80c_course
        for p in s80: g.step_game(p)
        if not ((sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d): continue
        for lead in (-1, 0, 1):
            cand80 = s80[:len(s80)+lead] if lead < 0 else (s80 + [N]*lead)
            jc.restore_mutable(gen, g, snap79); sj.refresh_base()
            for p in cand80: g.step_game(p)
            if not ((sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d): continue
            rr = int(sj.rng)
            if rr in v81_reqs:
                res = dial_v081_exact(rr, int(sj.gt))
                if res is None: continue
                for pt in res["pads"]: g.step_game(jc.GamePad(*pt))
                if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50:
                    tot_d = (len(cand80) - 1630) + res["hub_extra_f"]
                    if best is None or tot_d < best[0]:
                        best = (tot_d, cand80, rr, res["hub_extra_f"], ef)
                        print(f"  [0-GP HIT!!] v80_ef={ef:+d}f lead={lead} (dur={len(cand80)}f, {len(cand80)-1630:+d}f) -> req={rr:#06x} (hub_ef=+{res['hub_extra_f']}f) => net={tot_d:+d}f!!", flush=True)

    if best is not None and best[0] < cur_best_d:
        tot_d, best80, r80, hub_ef, _ = best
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
        if gt_ok == 10 and end_rngs == {"0xd5f4"}:
            full_17_base = tot_d + 10 + tail["delta_vs_us_f"]
            OUT_PATH.write_text(json.dumps({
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
            print(f"\n=== UPGRADED 17-STAR POST-V077 CHAIN ({cur_best_d:+d}f -> {tot_d:+d}f, SAVED -{cur_best_d-tot_d}f!!): total_base={full_17_base:+d}f, GT=10/10, exit=['0xd5f4'] ===", flush=True)
    else:
        print(f"Done in {time.time()-t0:.1f}s (no better 0-GP hit than {cur_best_d:+d}f).", flush=True)

if __name__ == "__main__":
    main()
