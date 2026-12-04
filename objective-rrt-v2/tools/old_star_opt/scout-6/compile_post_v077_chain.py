#!/usr/bin/env python3
"""Pre-wire & verify the exact post-V077 domino chain:
  V077 exit (L6A2 0x192d [-4693, 2157, 1828], rng=0xa71d, thi=0x47)
    -> V078 (910f, +0f) + V079 (1191f, +0f) + V080 (1608f = -22f!)
    -> LIVE V081 (apply_v081_exact.py, 15 THI-exit slots!)
    -> UNIVERSAL SL 7/7 + WDW 7/7 TAIL (sl7_wdw7_tail_from_0xfe4e.json, +99f, 10/10 arbitrary GT!)
    -> L6A2 0x1926 [-659, 1613, -350] thi=0x7f sl=0x7f wdw=0x7f rng=0xd5f4!

Checks BOTH US order (V078 -> V079 -> V080 -> V081) and cheap thi_walks dialing to hit
the FASTEST apply_v081_exact.py slot (e.g. 0xba9b +36f or 0x9d05 +54f instead of 0xb03f +164f!!).
Saves: runs/old_star_opt/scout-6/2f_onpace/post_v077_to_v092_from_0xa71d.json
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
def rng_dist(a, b): return (RNG_IDX[b & 0xFFFF] - RNG_IDX[a & 0xFFFF]) % N_RNG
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

def gen_thi_tiny_walks(gen, g, sj, snap_thi_exit, v78_base_hub, v78_c):
    jc.restore_mutable(gen, g, snap_thi_exit); sj.refresh_base()
    r0 = sj.rng
    idle_f = None
    for k, p in enumerate(v78_base_hub):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201:
            idle_f = k + 1; break
    pre_idle = list(v78_base_hub[:idle_f])
    jc.restore_mutable(gen, g, snap_thi_exit); sj.refresh_base()
    for p in pre_idle: g.step_game(p)
    snap_idle = jc.dump_mutable(gen, g)
    iy = float(sj.pos[1])
    N = jc.GamePad(0, 0, 0)
    gp_seq = [jc.GamePad(jc.A_BTN, 0, 0), jc.GamePad(jc.Z_TRIG, 0, 0)] + [N]*44

    cand = {0: (0, list(v78_base_hub))}
    wps = [
        (-4693, 1945), (-4600, 1828), (-4785, 1828), (-4560, 1770), (-4825, 1770),
        (-4630, 1740), (-4755, 1740), (-4693, 1720), (-4615, 1880), (-4770, 1880),
        (-4655, 1790), (-4730, 1790),
    ]
    for n_gp in (0, 1):
        pref = gp_seq * n_gp
        for wx, wz in wps:
            for d1 in range(0, 28, 2):
                for skid, dive in [(0, -1), (5, -1), (0, max(0, d1 - 3))]:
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
                    ef = len(hub) - len(v78_base_hub)
                    if ef > 70: continue
                    dt = rng_dist(r0, sj.rng)
                    if dt not in cand or ef < cand[dt][0]:
                        cand[dt] = (ef, hub)
    # Verify on V078!
    out = []
    for dt, (ef, hub) in sorted(cand.items(), key=lambda kv: (kv[1][0], kv[0])):
        jc.restore_mutable(gen, g, snap_thi_exit); sj.refresh_base()
        for p in hub + v78_c: g.step_game(p)
        if (sj.course_stars[12] & 0x08) and sj.level == 6 and sj.action == 0x192d:
            out.append((ef, dt, hub))
    print(f"  [THI walks] {len(out)} V078-verified THI Tiny walks (<=30f: {sum(1 for e,_,_ in out if e<=30)})", flush=True)
    return out

def main():
    t0 = time.time()
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); sj = jc.FastState(g, jc.JP)

    # Boot authentic L6A2 0x192d [-4693, 2157, 1828] state (from chain/v076!) and inject rng=0xa71d (US V077 exit!)
    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, p78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, p79 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64"))
    _, p80 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    for p in p76: g.step_game(p)
    # Simulate V077 collected (thi = 0x47, rng = 0xa71d)
    jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", 0xa71d))
    # Also set thi_mask to 0x47 in save buffer for authentic Act-5/6 unlock!
    sf_idx = max(1, jc.read_i16(sj.base, jc.JP["gCurrSaveFileNum"])) - 1
    thi_addr = jc.JP["gSaveBuffer"] + sf_idx * jc.SAVE_FILE_STRIDE + jc.SAVE_FILE_COURSE_STARS + 12
    jc.write_bytes(g, thi_addr, bytes([0x47]))
    snap_v77_ex = jc.dump_mutable(gen, g)
    print(f"Anchored simulated V077 exit: L{sj.level}A{sj.area} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} thi={sj.course_stars[12]:#x} rng={sj.rng:#06x} (IDX={RNG_IDX[sj.rng]})", flush=True)

    v78_hub = list(p78[131831 : 131831 + 263])
    v78_c = list(p78[131831 + 263 : -1])  # 910f (+0f, exits y=2157!)
    us_v79_hub = list(us_pads[97805 : 97805 + 328])
    v79_c = list(p79[132742 + 420 :])     # 863f (total 1191f = +0f!)
    v80_c = list(p80[132742 + 290 :])     # 1345f (total 1608f = -22f!)
    N = jc.GamePad(0, 0, 0)

    v81_reqs = {r: (t, ef, btot) for r, t, ef, btot in get_v081_req_rngs()}
    print(f"Loaded {len(v81_reqs)} apply_v081_exact THI-exit slots: {[(hex(r), ef, RNG_IDX[r]) for r, (_, ef, _) in sorted(v81_reqs.items(), key=lambda kv: kv[1][1])[:8]]}", flush=True)

    # 1. Test EXACT US order first: V078 (910f) -> V079 (1191f) -> V080 (1608f, -22f!) -> dial_v081_exact!
    jc.restore_mutable(gen, g, snap_v77_ex); sj.refresh_base()
    for p in v78_hub + v78_c: g.step_game(p)
    print(f"  Direct V078 (910f): thi={sj.course_stars[12]:#x} act={sj.action:#x} rng={sj.rng:#06x} (IDX={RNG_IDX[sj.rng]})", flush=True)
    for p in us_v79_hub + v79_c: g.step_game(p)
    print(f"  Direct V079 (1191f): thi={sj.course_stars[12]:#x} act={sj.action:#x} rng={sj.rng:#06x} (IDX={RNG_IDX[sj.rng]})", flush=True)
    snap_pre80 = jc.dump_mutable(gen, g)
    for p in v78_hub + v80_c: g.step_game(p)
    print(f"  Direct V080 (1608f, -22f!): thi={sj.course_stars[12]:#x} act={sj.action:#x} rng={sj.rng:#06x} (IDX={RNG_IDX[sj.rng]}) in_v81={int(sj.rng) in v81_reqs}", flush=True)

    # 2. Generate THI Tiny walks & search V078/V079/V080 for FASTEST V081 slot hit!
    thi_walks = gen_thi_tiny_walks(gen, g, sj, snap_v77_ex, v78_hub, v78_c)
    best_hit = None  # (tot_delta, steps, req_rng, v81_res)

    # First try dialing V080 directly from snap_pre80 (after exact direct V078->V079)!
    # Note: apply_v081_exact expects act=0x192d, at=0, pos=(-4693, 2153, 1828) -> check both 0f and +1f ([N]) after V080!
    for ef80, _, h80 in thi_walks:
        jc.restore_mutable(gen, g, snap_pre80); sj.refresh_base()
        s80 = h80 + v80_c
        for p in s80: g.step_game(p)
        if not ((sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d):
            continue
        r80 = int(sj.rng)
        if r80 in v81_reqs:
            # Test dial_v081_exact with 0f and +1f (y=2157 -> 2153)!
            sn80 = jc.dump_mutable(gen, g)
            for lead in (0, 1):
                jc.restore_mutable(gen, g, sn80); sj.refresh_base()
                if lead: g.step_game(N)
                res = dial_v081_exact(int(sj.rng), int(sj.gt))
                if res is None: continue
                for pt in res["pads"]: g.step_game(jc.GamePad(*pt))
                if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50 and int(sj.rng) == 0xfe4e:
                    tot_d = (910 - 910) + (1191 - 1191) + (len(s80) + lead - 1630) + res["hub_extra_f"]
                    if best_hit is None or tot_d < best_hit[0]:
                        best_hit = (tot_d, [("V078_THI_S4", v78_hub + v78_c), ("V079_THI_S5", us_v79_hub + v79_c), ("V080_THI_S6", s80 + [N]*lead)], r80, res)
                        print(f"  [HIT V081 FROM 0xa71d!!] direct78+79 + V080(ef={ef80},lead={lead}) -> req={r80:#06x} v81_hub_ef=+{res['hub_extra_f']}f net_base_delta={tot_d:+d}f!!", flush=True)

    # Also try dialing V078 (thi_walks) -> V079 -> V080 (thi_walks) for even faster V081 slot (like 0xba9b +26f!)
    if best_hit is None or best_hit[0] > 30:
        for ef78, _, h78 in thi_walks[:15]:
            jc.restore_mutable(gen, g, snap_v77_ex); sj.refresh_base()
            s78 = h78 + v78_c
            for p in s78: g.step_game(p)
            if not ((sj.course_stars[12] & 0x08) and sj.level == 6 and sj.action == 0x192d): continue
            s79 = us_v79_hub + v79_c
            for p in s79: g.step_game(p)
            if not ((sj.course_stars[12] & 0x10) and sj.level == 6 and sj.action == 0x192d): continue
            sn79 = jc.dump_mutable(gen, g)
            for ef80, _, h80 in thi_walks[:15]:
                jc.restore_mutable(gen, g, sn79); sj.refresh_base()
                s80 = h80 + v80_c
                for p in s80: g.step_game(p)
                if not ((sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d): continue
                r80 = int(sj.rng)
                if r80 in v81_reqs:
                    sn80 = jc.dump_mutable(gen, g)
                    for lead in (0, 1):
                        jc.restore_mutable(gen, g, sn80); sj.refresh_base()
                        if lead: g.step_game(N)
                        res = dial_v081_exact(int(sj.rng), int(sj.gt))
                        if res is None: continue
                        for pt in res["pads"]: g.step_game(jc.GamePad(*pt))
                        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50 and int(sj.rng) == 0xfe4e:
                            tot_d = ef78 + (len(s80) + lead - 1630) + res["hub_extra_f"]
                            if best_hit is None or tot_d < best_hit[0]:
                                best_hit = (tot_d, [("V078_THI_S4", s78), ("V079_THI_S5", s79), ("V080_THI_S6", s80 + [N]*lead)], r80, res)
                                print(f"  [HIT V081 FROM 0xa71d!!] V078(ef={ef78})->V079->V080(ef={ef80},lead={lead}) -> req={r80:#06x} v81_hub_ef=+{res['hub_extra_f']}f net_base_delta={tot_d:+d}f!!", flush=True)

    if best_hit is not None:
        tot_d, thi_steps, r80, _ = best_hit
        tail = json.loads(TAIL_PATH.read_text())
        # Verify 10/10 arbitrary GT end-to-end from 0xa71d -> V078 -> V079 -> V080 -> V081 -> SL 7/7 -> WDW 7/7!
        gt_ok = 0; end_rngs = set()
        for dgt in [0, 1, 7, 19, 31, 63, 127, 509, 2048, 10000]:
            jc.restore_mutable(gen, g, snap_v77_ex); sj.refresh_base()
            jc.write_bytes(g, jc.JP["gGlobalTimer"], struct.pack("<I", (int(sj.gt) + dgt) & 0xFFFFFFFF))
            for _, sq in thi_steps:
                for p in sq: g.step_game(p)
            res81 = dial_v081_exact(int(sj.rng), int(sj.gt))
            if res81 is None: continue
            for pt in res81["pads"]: g.step_game(jc.GamePad(*pt))
            for pt in tail["pads"]: g.step_game(jc.GamePad(*pt))
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.course_stars[12] == 0x7F and sj.course_stars[9] == 0x7F and sj.course_stars[10] == 0x7F:
                gt_ok += 1; end_rngs.add(f"0x{sj.rng:04x}")
        out_path = OUT_DIR / "post_v077_to_v092_from_0xa71d.json"
        out_path.write_text(json.dumps({
            "start_req": "L6A2 0x192d [-4693, 2157, 1828] thi=0x47 rng=0xa71d (US V077 exit!)",
            "v081_req_rng": f"0x{r80:04x}",
            "thi_tail_base_delta_f": tot_d,
            "gt_invariance": f"{gt_ok}/10",
            "exit_rngs": sorted(end_rngs),
            "thi_steps": [{"visit": nm, "dur_f": len(sq), "pads": [(p.button, p.stick_x, p.stick_y) for p in sq]} for nm, sq in thi_steps],
        }))
        print(f"\n=== LOCKED POST-V077 CHAIN (17 STARS: V078..V092!) in {time.time()-t0:.1f}s: net_base_delta={tot_d:+d}f, GT={gt_ok}/10, exit={sorted(end_rngs)} -> {out_path} ===", flush=True)
    else:
        print(f"\nNo V081 slot hit directly from 0xa71d yet in {time.time()-t0:.1f}s (will check exact V080 exit IDX!).", flush=True)

if __name__ == "__main__":
    main()
