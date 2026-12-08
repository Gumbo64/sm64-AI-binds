#!/usr/bin/env python3
"""On-Pace 2F Continuous Compiler (V074..V092 anchored on milestone2_v000_v073_78star_jp.m64).

Checkpoint 2 (98* — TTM 7/7 + 2F Toad + THI 5/7 + SL 7/7 LIVE + WDW 7/7 LIVE!):
  milestone2 (117,867f, 78*, TTM 7/7)
    -> V074 (2F Toad, 743f) + V076_course (THI:S1, 856f, 100% RG!)
    -> US V075 (THI:S2, 783f!) -> V078 (THI:S4, 911f) -> V079 (THI:S5, 1191f!) -> V080 (THI:S6, 1608f = -22f!)
    -> SL 7/7: V081_walk+V082 (811f) -> {V086, V084, V083, V085} (+0f, dialed!) -> LIVE V081 (SL:100c+S5 exact-RNG 0x8ffb!)
    -> WDW 7/7: V088_s1 (935f) + V087 (1170f, +2f combined!) -> {V092, V090, V089} (+0f, dialed!) -> LIVE V091 (WDW:100c+S5 exact-RNG 0x9568 -> 0x4be9!)

Strict CPU/file rules: 1T nice -n 10, pure jp_core (no numpy), outputs under runs/old_star_opt/scout-6/2f_onpace/.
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
from apply_v081_exact import build_v081_from_l10a2

OUT_DIR = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
V091_PKG_PATH = ROOT / "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json"
V091_WIDE_PATH = OUT_DIR / "v091_wide_slots.json"
V081_WIDE_PATH = OUT_DIR / "v081_sl_wide_slots.json"
SL_WALKS_PATH = OUT_DIR / "sl_cheap_dust_walks.json"
ANCHOR_M64 = ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"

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
def rng_dist(a, b): return (RNG_IDX[b & 0xFFFF] - RNG_IDX[a & 0xFFFF]) % len(RNG_SEQ)

def steer_to(sj, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return jc.GamePad(
        btn,
        int(max(-127, min(127, round(-mag * math.sin(rel))))),
        int(max(-127, min(127, round(mag * math.cos(rel))))),
    )

def fix_jp_m64_header(path: Path):
    data = bytearray(path.read_bytes())
    n_samples = (len(data) - 0x400) // 4
    struct.pack_into("<I", data, 0x0C, n_samples)
    struct.pack_into("<I", data, 0x18, n_samples)
    struct.pack_into("<I", data, 0xE4, 0x4EAA3D0E)
    struct.pack_into("<H", data, 0xE8, 0x004A)
    path.write_bytes(data)

def gen_thi_tiny_walks(gen, g, sj, snap_thi_exit, v78_base_hub):
    """Generate cheap (+0..+30f) L6A2 dust walks from THI exit (0x192d [-4693, 2157, 1828]) into THI Tiny painting (L13A2)."""
    jc.restore_mutable(gen, g, snap_thi_exit); sj.refresh_base()
    r0 = sj.rng
    idle_f = None
    paint_pos = None
    for k, p in enumerate(v78_base_hub):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201:
            idle_f = k + 1
        if paint_pos is None and sj.action == 0x1300:
            paint_pos = (float(sj.pos[0]), float(sj.pos[1]), float(sj.pos[2]))
    pre_idle = list(v78_base_hub[:idle_f])
    jc.restore_mutable(gen, g, snap_thi_exit); sj.refresh_base()
    for p in pre_idle: g.step_game(p)
    snap_idle = jc.dump_mutable(gen, g)
    ix, iy, iz = float(sj.pos[0]), float(sj.pos[1]), float(sj.pos[2])
    px, py, pz = paint_pos
    print(f"  [THI hub] idle@{idle_f} pos=({ix:.1f},{iy:.1f},{iz:.1f}) -> paint=({px:.1f},{py:.1f},{pz:.1f})", flush=True)

    N = jc.GamePad(0, 0, 0)
    walks = {0: (0, list(v78_base_hub))}
    gp_seq = [jc.GamePad(jc.A_BTN, 0, 0), jc.GamePad(jc.Z_TRIG, 0, 0)] + [N]*44
    for n_gp in (1, 2):
        jc.restore_mutable(gen, g, snap_thi_exit); sj.refresh_base()
        seq = pre_idle + gp_seq * n_gp + list(v78_base_hub[idle_f:])
        for p in seq: g.step_game(p)
        if sj.level == 13:
            dt = rng_dist(r0, sj.rng)
            ef = len(seq) - len(v78_base_hub)
            if dt not in walks or ef < walks[dt][0]:
                walks[dt] = (ef, seq)

    # THI Tiny painting is at (-4680, 1415, 3063.8); Mario spawns on platform y=1357 around (-4693, 1828).
    # Side-step/skid/dive/GP around spawn, then steer to (-4686, 1945) and LONG-JUMP (Z -> A) straight into painting!
    wps = [
        (-4693, 1945), (-4600, 1828), (-4785, 1828), (-4560, 1770), (-4825, 1770),
        (-4630, 1740), (-4755, 1740), (-4693, 1720), (-4615, 1880), (-4770, 1880),
    ]
    for n_gp in (0, 1, 2):
        pref = gp_seq * n_gp
        for wx, wz in wps:
            for d1 in range(0, 28, 3):
                for skid, dive in [(0, -1), (5, -1), (0, max(0, d1 - 3))]:
                    if d1 == 0 and (skid > 0 or dive >= 0): continue
                    jc.restore_mutable(gen, g, snap_idle); sj.refresh_base()
                    seq = []
                    for p in pref: g.step_game(p); seq.append(p)
                    for kf0 in range(d1):
                        btn0 = jc.B_BTN if kf0 == dive else 0
                        p = steer_to(sj, wx, wz, btn=btn0); g.step_game(p); seq.append(p)
                    for _ in range(skid):
                        p = steer_to(sj, -4693.0, 1700.0); g.step_game(p); seq.append(p)
                    entered = False
                    lj_phase = 0
                    for kf in range(145):
                        if sj.level == 13: entered = True; break
                        if sj.action == 0x1300:
                            p = N
                        elif lj_phase == 0:
                            if sj.pos[2] > 1920.0 and abs(sj.pos[0] + 4686.0) < 95.0 and sj.pos[1] <= iy + 2.0 and sj.fvel > 12.0:
                                p = steer_to(sj, -4680.0, 3150.0, btn=jc.Z_TRIG)
                                lj_phase = 1
                            else:
                                tx = -4686.0 if sj.pos[2] < 1940.0 else -4680.0
                                tz = 2100.0 if sj.pos[2] < 1920.0 else 3150.0
                                p = steer_to(sj, tx, tz, btn=0)
                        elif lj_phase <= 8:
                            p = steer_to(sj, -4680.0, 3150.0, btn=jc.A_BTN)
                            lj_phase += 1
                        else:
                            p = steer_to(sj, -4680.0, 3150.0, btn=0)
                        g.step_game(p); seq.append(p)
                    if not entered: continue
                    hub = pre_idle + seq[:-1]
                    ef = len(hub) - len(v78_base_hub)
                    if ef > 105: continue
                    dt = rng_dist(r0, sj.rng)
                    if dt not in walks or ef < walks[dt][0]:
                        walks[dt] = (ef, hub)

    # Keep only walks that pass V078 cleanly to L6A2 0x192d [-4693, 2157, 1828]!
    out = sorted([(ef, dt, hub) for dt, (ef, hub) in walks.items()], key=lambda x: (x[0], x[1]))
    print(f"  [THI hub] Generated {len(out)} distinct-drng THI Tiny walks (<=36f: {sum(1 for e,_,_ in out if e<=36)}, <=105f: {len(out)})", flush=True)
    return out

def gen_wdw_cheap_walks(gen, g, sj, snap_wdw_exit, v89_base_hub, v89_course):
    """Generate cheap (+0..+30f) low-water WDW dust walks verified on uncollected V089 (623f)!"""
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
        (-610, 40), (-710, 40), (-550, 160), (-770, 160),
    ]
    for wx, wz in wps:
        for d1 in range(0, 34, 2):
            for skid in (0, 4, 7):
                if d1 == 0 and skid > 0: continue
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
                if ef > 30: continue
                dt = rng_dist(r0, sj.rng)
                if dt not in cand or ef < cand[dt][0]:
                    cand[dt] = (ef, hub)

    verified = []
    for dt, (ef, hub) in sorted(cand.items(), key=lambda kv: (kv[1][0], kv[0])):
        jc.restore_mutable(gen, g, snap_wdw_exit); sj.refresh_base()
        for p in hub: g.step_game(p)
        for p in v89_course: g.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x08):
            verified.append((ef, dt, hub))
    print(f"  [WDW hub] Verified {len(verified)}/{len(cand)} cheap low-water WDW dust walks (<=30f)", flush=True)
    return verified

def main():
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)

    # Load anchor + all donor m64s
    hdr, pm2 = jc.load_m64(str(ANCHOR_M64))
    _, us_pads = jc.load_m64(jc.US_M64)
    _, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, p75 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v075_thi_s2_opt.m64"))
    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, p78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, p79 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64"))
    _, p80 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64"))
    _, p80c = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    _, p81 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v081.m64"))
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

    # Load V081 & V091 FULL-COURSE VERIFIED wide slot tables + cheap SL walks!
    v81_wide = json.loads(V081_WIDE_PATH.read_text())
    v81_slots = {int(s["req_l6a2_rng"], 16): s for s in v81_wide["slots"]}
    sl_walks_raw = json.loads(SL_WALKS_PATH.read_text())
    sl_walks = [(w["extra_f"], w["dt"], [jc.GamePad(*p) for p in w["pads"]]) for w in sl_walks_raw]

    v91_pkg = json.loads(V091_PKG_PATH.read_text())
    v91_wide = json.loads(V091_WIDE_PATH.read_text())
    v91_course = [jc.GamePad(*p) for p in v91_pkg["course_pads"]]
    v91_slots = {int(s["req_l6a2_rng"], 16): s for s in v91_wide["slots"]}
    print(f"Loaded V081 SL slots: {len(v81_slots)} (+ {len(sl_walks)} SL walks) | V091 WDW slots: {len(v91_slots)}", flush=True)

    # Slices
    v74_s = list(p74[130152:])
    us_v75_c = list(us_pads[91924 + 737 : 93181])  # 520f!
    s3_v75_c = list(p75[130895:])                  # 601f fallback
    v78_hub = list(p78[131831 : 131831 + 263])
    v78_c = list(p78[131831 + 263 : -1])  # trims 1f so V078 exits at exact y=2157.0 (910f = +0f vs US!)
    v76_c = list(p76[130811 + 164 :])
    us_v79_hub = list(us_pads[97805 : 97805 + 328])
    us_v75_hub = list(us_pads[97805 : 97805 + 330])  # exact L13A2 frame for US520/S3_601!
    v79_c = list(p79[132742 + 420 :])
    v80_c = list(p80[132742 + 290 :])

    v81_walk = list(p81[len(p80c):])
    v82_c = list(p82[134709:])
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

    N = jc.GamePad(0, 0, 0)

    # Boot anchor milestone2 (117,867f, 78*, TTM 7/7)
    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pm2:
        g.step_game(p)
    compiled = list(pm2)
    visits_log = []
    print(f"Booted anchor milestone2: {len(compiled)}f, stars={sj.stars}, L{sj.level}A{sj.area} act={sj.action:#x} rng={sj.rng:#06x} gt={sj.gt}", flush=True)

    def commit(name, seq, us_ref, extra_note=""):
        for p in seq:
            g.step_game(p)
        compiled.extend(seq)
        rec = {
            "visit": name,
            "dur_f": len(seq),
            "us_f": us_ref,
            "delta_f": len(seq) - us_ref if us_ref is not None else None,
            "cum_f": len(compiled),
            "stars": int(sj.stars),
            "thi": f"0x{sj.course_stars[12]:02x}",
            "sl": f"0x{sj.course_stars[9]:02x}",
            "wdw": f"0x{sj.course_stars[10]:02x}",
            "act": f"0x{sj.action:x}",
            "rng": f"0x{sj.rng:04x}",
            "note": extra_note,
        }
        visits_log.append(rec)
        df_s = f"{rec['delta_f']:+4d}f" if rec["delta_f"] is not None else "  n/a"
        print(f"  [OK] {name:16s} dur={len(seq):4d}f ({df_s}) cum={len(compiled):6d}f stars={sj.stars:3d} thi={rec['thi']} sl={rec['sl']} wdw={rec['wdw']} rng={rec['rng']} {extra_note}", flush=True)

    # =========================================================================
    # STAGE A: V074 (2F Toad, 743f) + V076_course (THI:S1, 856f, 100% RG!)
    # =========================================================================
    print("\n=== STAGE A: V074 (2F Toad) + V076 (THI:S1, 100% RG!) ===", flush=True)
    snap_m2 = jc.dump_mutable(gen, g)
    best_74_76 = None
    for trim in (-4, -3, -2, -1, 0, 1, 2):
        jc.restore_mutable(gen, g, snap_m2); sj.refresh_base()
        s74 = v74_s if trim == 0 else (v74_s[:len(v74_s)+trim] if trim < 0 else v74_s + [N]*trim)
        seq = s74 + v76_c
        for p in seq: g.step_game(p)
        if bool(sj.save_flags & 0x02000000) and (sj.course_stars[12] & 0x01) and sj.level == 6 and sj.action == 0x192d:
            if best_74_76 is None or len(seq) < best_74_76[0]:
                best_74_76 = (len(seq), seq, f"trim={trim}")
    if best_74_76 is None:
        seq = list(p74[130152:130811]) + list(p76[130811:])
        jc.restore_mutable(gen, g, snap_m2); sj.refresh_base()
        for p in seq: g.step_game(p)
        if bool(sj.save_flags & 0x02000000) and (sj.course_stars[12] & 0x01) and sj.level == 6 and sj.action == 0x192d:
            best_74_76 = (len(seq), seq, "chain_v076_direct")
    assert best_74_76 is not None, "STAGE A V074+V076 failed!"
    jc.restore_mutable(gen, g, snap_m2); sj.refresh_base()
    # Combined US budget for V074+V075+V076 is 1257 + 1119 = 2376f (here V074+V076 takes ~1599f, leaving 777f for V075!)
    commit("V074+V076_THI_S1", best_74_76[1], 1257 + 1119 - 783, best_74_76[2])

    # =========================================================================
    # STAGE B: THI remaining non-100c: V078 (Tiny, dialed) -> V075 (Huge, US 520f!) -> V080 (Tiny, -22f, dialed) -> V079 (Huge, 1191f!)
    # =========================================================================
    print("\n=== STAGE B: THI (V078 -> US V075 Huge -> V080 -22f -> V079 Huge 1191f) ===", flush=True)
    snap_thi0 = jc.dump_mutable(gen, g)
    thi_walks = gen_thi_tiny_walks(gen, g, sj, snap_thi0, v78_hub)

    # First: V078 (Tiny, 100% RG) dialed via thi_walks -> V075 (Huge: us_v79_hub 328f + US520 520f = 848f, or S3_601 = 929f)!
    best_78_75 = None
    for ef78, _, h78 in thi_walks:
        jc.restore_mutable(gen, g, snap_thi0); sj.refresh_base()
        seq78 = h78 + v78_c
        for p in seq78: g.step_game(p)
        if not ((sj.course_stars[12] & 0x08) and sj.level == 6 and sj.action == 0x192d):
            continue
        sn78 = jc.dump_mutable(gen, g)
        for nm, c75, shifts in [("US520", us_v75_c, (0,)), ("S3_601", s3_v75_c, (0, -1, 1))]:
            for sh in shifts:
                hu = us_v75_hub if sh == 0 else (us_v75_hub + [N]*sh if sh > 0 else us_v75_hub[:len(us_v75_hub)+sh])
                seq75 = hu + c75
                tot = len(seq78) + len(seq75)
                if best_78_75 is not None and tot >= best_78_75[0]:
                    continue
                jc.restore_mutable(gen, g, sn78); sj.refresh_base()
                for p in seq75: g.step_game(p)
                if (sj.course_stars[12] & 0x02) and sj.level == 6 and sj.action == 0x192d:
                    best_78_75 = (tot, seq78, seq75, f"ef78={ef78}", f"{nm},sh={sh}")
        if best_78_75 is not None and best_78_75[0] <= 910 + 855:
            break
    if best_78_75 is None:
        # Also try V078 with base walk + V080 first to scramble RNG -> V075!
        print("  [THI] Trying direct V075 first (from V076 exit) with GP/dust -> V078...", flush=True)
        for sh in (0, -1, 1):
            for nm, c75 in [("US520", us_v75_c), ("S3_601", s3_v75_c)]:
                hu = us_v75_hub if sh == 0 else (us_v75_hub + [N]*sh if sh > 0 else us_v75_hub[:len(us_v75_hub)+sh])
                jc.restore_mutable(gen, g, snap_thi0); sj.refresh_base()
                for p in hu + c75: g.step_game(p)
                if (sj.course_stars[12] & 0x02) and sj.level == 6 and sj.action == 0x192d:
                    # Then V078!
                    seq78 = v78_hub + v78_c
                    for p in seq78: g.step_game(p)
                    if (sj.course_stars[12] & 0x08) and sj.level == 6 and sj.action == 0x192d:
                        best_78_75 = (len(hu)+len(c75)+len(seq78), hu+c75, seq78, f"V075_first_{nm}", "V078_direct")
                        break
            if best_78_75 is not None: break
    assert best_78_75 is not None, "STAGE B V078->V075 failed!"
    _, seq_a, seq_b, na, nb = best_78_75
    jc.restore_mutable(gen, g, snap_thi0); sj.refresh_base()
    if na.startswith("V075_first"):
        commit("V075_THI_S2", seq_a, 783, na)
        commit("V078_THI_S4", seq_b, 910, nb)
    else:
        commit("V078_THI_S4", seq_a, 910, na)
        commit("V075_THI_S2", seq_b, 783, nb)

    # Next: V080 (Tiny, 1608f = -22f!, 35% pass) dialed via thi_walks -> V079 (Huge: us_v79_hub + v79_c = 1191f, 6% pass)!
    snap_pre80 = jc.dump_mutable(gen, g)
    best_80_79 = None
    for ef80, _, h80 in thi_walks:
        jc.restore_mutable(gen, g, snap_pre80); sj.refresh_base()
        seq80 = h80 + v80_c
        for p in seq80: g.step_game(p)
        if not ((sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d):
            continue
        sn80 = jc.dump_mutable(gen, g)
        # Try V079 directly (1191f) or with 1..2 GP (+46f/+92f) at idle_f=148 of us_v79_hub? Or scout-3/v079 (1283f)!
        for nm79, seq79 in [
            ("US_hub+c(1191)", us_v79_hub + v79_c),
            ("s3_v079(1283)", list(p79[132742:])),
        ]:
            tot = len(seq80) + len(seq79)
            if best_80_79 is not None and tot >= best_80_79[0]:
                continue
            jc.restore_mutable(gen, g, sn80); sj.refresh_base()
            for p in seq79: g.step_game(p)
            if (sj.course_stars[12] & 0x10) and sj.level == 6 and sj.action == 0x192d:
                best_80_79 = (tot, seq80, seq79, f"hub_ef={ef80}", nm79)
        if best_80_79 is not None and best_80_79[0] <= 1608 + 1191 + 15:
            break
    assert best_80_79 is not None, "STAGE B V080->V079 failed!"
    _, seq80, seq79, n80, n79 = best_80_79
    jc.restore_mutable(gen, g, snap_pre80); sj.refresh_base()
    commit("V080_THI_S6", seq80, 1630, n80)
    commit("V079_THI_S5", seq79, 1191, n79)

    # =========================================================================
    # STAGE C: SL 7/7 WITH LIVE V081 (SL:100c+S5 EXACT-RNG 0x8ffb -> 64/64 ALL-GT!)
    # =========================================================================
    print("\n=== STAGE C: SL 7/7 with LIVE V081 (SL:100c+S5 exact-RNG!) ===", flush=True)
    snap_thi_done = jc.dump_mutable(gen, g)
    best_81w_82 = None
    for lead in (0, 1, 2):
        for sh in (-1, 0, 1, 2, -2):
            jc.restore_mutable(gen, g, snap_thi_done); sj.refresh_base()
            w = [N]*lead + (v81_walk[:len(v81_walk)+sh] if sh < 0 else v81_walk + [N]*sh)
            seq = w + v82_c
            for p in seq: g.step_game(p)
            if (sj.course_stars[9] & 0x20) and sj.level == 6 and sj.action == 0x1926:
                if best_81w_82 is None or len(seq) < best_81w_82[0]:
                    best_81w_82 = (len(seq), seq, f"lead={lead},sh={sh}")
        if best_81w_82 is not None and best_81w_82[0] <= 812:
            break
    assert best_81w_82 is not None, "STAGE C V081_walk+V082 failed!"
    jc.restore_mutable(gen, g, snap_thi_done); sj.refresh_base()
    # Combined US V081+V082 = 1755+718 = 2473f -> V081_walk+V082 takes ~812f, leaving 1661f for V081!
    commit("V081w+V082_SL_S6", best_81w_82[1], 811, best_81w_82[2])

    # Run V086 direct (+0f, 100% RG), then 2-level dial {V084, V083, V085} into LIVE V081!
    snap_sl0 = jc.dump_mutable(gen, g)
    commit("V086_SL_S4", list(p86[137138:]), 769, "direct")

    snap_pre_sl_dial = jc.dump_mutable(gen, g)
    t_sl = time.time()
    best_sl_tail = None  # (tot_ef, ord_name, steps_list, v81_full_seq, v81_note)
    sl_trials = 0

    sl_orders = [
        ("84->83->85", ("V084_SL_S2", v84_c, 756, 0x02), ("V083_SL_S1", v83_c, 637, 0x01), ("V085_SL_S3", v85_c, 567, 0x04)),
        ("83->84->85", ("V083_SL_S1", v83_c, 637, 0x01), ("V084_SL_S2", v84_c, 756, 0x02), ("V085_SL_S3", v85_c, 567, 0x04)),
        ("84->85->83", ("V084_SL_S2", v84_c, 756, 0x02), ("V085_SL_S3", v85_c, 567, 0x04), ("V083_SL_S1", v83_c, 637, 0x01)),
        ("85->84->83", ("V085_SL_S3", v85_c, 567, 0x04), ("V084_SL_S2", v84_c, 756, 0x02), ("V083_SL_S1", v83_c, 637, 0x01)),
        ("83->85->84", ("V083_SL_S1", v83_c, 637, 0x01), ("V085_SL_S3", v85_c, 567, 0x04), ("V084_SL_S2", v84_c, 756, 0x02)),
        ("85->83->84", ("V085_SL_S3", v85_c, 567, 0x04), ("V083_SL_S1", v83_c, 637, 0x01), ("V084_SL_S2", v84_c, 756, 0x02)),
    ]

    sl_hit_time = None
    sl_done = False
    for ord_name, v1, v2, v3 in sl_orders:
        if sl_done:
            break
        n1, c1, u1, b1 = v1; n2, c2, u2, b2 = v2; n3, c3, u3, b3 = v3
        for ef1, _, h1 in sl_walks[:6]:
            if sl_done or (best_sl_tail is not None and ef1 >= best_sl_tail[0]):
                break
            jc.restore_mutable(gen, g, snap_pre_sl_dial); sj.refresh_base()
            s1 = h1 + c1
            for p in s1: g.step_game(p)
            if not ((sj.course_stars[9] & b1) and sj.level == 6 and sj.action == 0x1926):
                continue
            sn1 = jc.dump_mutable(gen, g)
            for ef2, _, h2 in sl_walks:
                if sl_done or (best_sl_tail is not None and ef1 + ef2 >= best_sl_tail[0]):
                    continue
                jc.restore_mutable(gen, g, sn1); sj.refresh_base()
                s2 = h2 + c2
                for p in s2: g.step_game(p)
                if not ((sj.course_stars[9] & b2) and sj.level == 6 and sj.action == 0x1926):
                    continue
                sn2 = jc.dump_mutable(gen, g)
                for ef3, _, h3 in sl_walks:
                    if sl_done or (best_sl_tail is not None and ef1 + ef2 + ef3 >= best_sl_tail[0]):
                        continue
                    sl_trials += 1
                    if sl_trials % 300 == 0:
                        el = time.time() - t_sl
                        print(f"    [SL dial] trials={sl_trials} ({sl_trials/max(0.1,el):.1f}/s, {el:.1f}s) ord={ord_name} best={best_sl_tail[0] if best_sl_tail else None}", flush=True)
                    if sl_hit_time is not None and (time.time() - sl_hit_time) > 25.0:
                        sl_done = True; break
                    jc.restore_mutable(gen, g, sn2); sj.refresh_base()
                    s3 = h3 + c3
                    for p in s3: g.step_game(p)
                    if not ((sj.course_stars[9] & b3) and sj.level == 6 and sj.action == 0x1926):
                        continue
                    r_exit = int(sj.rng)
                    slot = v81_slots.get(r_exit)
                    if slot is not None:
                        # Live-verify V081 full course!
                        hub_p = [jc.GamePad(*p) for p in slot["hub_pads"]]
                        for p in hub_p: g.step_game(p)
                        if not (sj.level == 10 and sj.area == 2 and int(sj.rng) == 0x3F3E):
                            continue
                        as_course_t, gt_wait, _ = build_v081_from_l10a2(int(sj.gt))
                        as_course = [jc.GamePad(*p) for p in as_course_t]
                        for p in as_course: g.step_game(p)
                        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50:
                            tot_ef = ef1 + ef2 + ef3 + int(slot["extra_frames"]) + int(gt_wait)
                            if sl_hit_time is None:
                                sl_hit_time = time.time()
                            if best_sl_tail is None or tot_ef < best_sl_tail[0]:
                                best_sl_tail = (
                                    tot_ef, ord_name,
                                    [(n1, s1, u1, f"ef={ef1}"), (n2, s2, u2, f"ef={ef2}"), (n3, s3, u3, f"ef={ef3}")],
                                    hub_p + as_course,
                                    f"EXACT_RNG req={r_exit:#06x} hub_ef={slot['extra_frames']} gw={gt_wait} ord={ord_name}",
                                )
                                print(f"  [HIT V081!] trial={sl_trials} ({time.time()-t_sl:.1f}s) ord={ord_name} req={r_exit:#06x} ef=({ef1}+{ef2}+{ef3}+hub:{slot['extra_frames']}+gw:{gt_wait}) = +{tot_ef}f!!", flush=True)
                                if tot_ef <= 75:
                                    sl_done = True; break
                if sl_done: break
            if sl_done: break

    assert best_sl_tail is not None, f"STAGE C failed to hit V081 in {sl_trials} trials!"
    _, _, sl_steps, v81_full, v81_note = best_sl_tail
    jc.restore_mutable(gen, g, snap_pre_sl_dial); sj.refresh_base()
    for nm, sq, uf, nt in sl_steps:
        commit(nm, sq, uf, nt)
    commit("V081_SL_100c+S5", v81_full, 1755 + 718 - 811, v81_note)

    # =========================================================================
    # STAGE D: WDW 7/7 — V088_s1 (935f) + V087 (1170f) + {V092,V090,V089} -> LIVE V091 (+9f exact-RNG!)
    # =========================================================================
    print("\n=== STAGE D: WDW 7/7 with LIVE V091 (+9f exact-RNG!) ===", flush=True)
    commit("V088_WDW_S1", v88_s1_s, 935, "scout-1_from_SL")

    snap_after_88 = jc.dump_mutable(gen, g)
    wdw_walks = gen_wdw_cheap_walks(gen, g, sj, snap_after_88, v89_hub, v89_c)

    best_87 = None
    for ef87, _, h87 in wdw_walks:
        jc.restore_mutable(gen, g, snap_after_88); sj.refresh_base()
        seq87 = h87 + v87_c
        for p in seq87: g.step_game(p)
        if (sj.course_stars[10] & 0x04) and sj.level == 6 and sj.action == 0x1926:
            best_87 = (ef87, seq87)
            break
    assert best_87 is not None, "STAGE D failed V087!"
    jc.restore_mutable(gen, g, snap_after_88); sj.refresh_base()
    commit("V087_WDW_S3", best_87[1], 2103 - 935, f"hub_ef={best_87[0]}")

    snap_after_87 = jc.dump_mutable(gen, g)
    t_wdw = time.time()
    best_wdw_tail = None
    wdw_trials = 0
    wdw_orders = [
        ("92->90->89", ("V092_WDW_S2", v92_c, 770, 0x02, -1), ("V090_WDW_S6", v90_c, 801, 0x20, 0), ("V089_WDW_S4", v89_c, 623, 0x08, 0)),
        ("90->92->89", ("V090_WDW_S6", v90_c, 801, 0x20, 0),  ("V092_WDW_S2", v92_c, 770, 0x02, -1), ("V089_WDW_S4", v89_c, 623, 0x08, 0)),
        ("92->89->90", ("V092_WDW_S2", v92_c, 770, 0x02, -1), ("V089_WDW_S4", v89_c, 623, 0x08, 0),  ("V090_WDW_S6", v90_c, 801, 0x20, 0)),
        ("89->92->90", ("V089_WDW_S4", v89_c, 623, 0x08, 0),  ("V092_WDW_S2", v92_c, 770, 0x02, -1), ("V090_WDW_S6", v90_c, 801, 0x20, 0)),
    ]

    wdw_hit_time = None
    wdw_done = False
    for ord_name, v1, v2, v3 in wdw_orders:
        if wdw_done:
            break
        n1, c1, u1, b1, sh1 = v1; n2, c2, u2, b2, sh2 = v2; n3, c3, u3, b3, sh3 = v3
        for ef1, _, h1 in wdw_walks[:5]:
            if wdw_done or (best_wdw_tail is not None and ef1 >= best_wdw_tail[0]):
                break
            jc.restore_mutable(gen, g, snap_after_87); sj.refresh_base()
            s1 = (h1[:-1] if sh1 == -1 else h1) + c1
            for p in s1: g.step_game(p)
            if not ((sj.course_stars[10] & b1) and sj.level == 6 and sj.action == 0x1926):
                continue
            sn1 = jc.dump_mutable(gen, g)
            for ef2, _, h2 in wdw_walks:
                if wdw_done or (best_wdw_tail is not None and ef1 + ef2 >= best_wdw_tail[0]):
                    continue
                jc.restore_mutable(gen, g, sn1); sj.refresh_base()
                s2 = (h2[:-1] if sh2 == -1 else h2) + c2
                for p in s2: g.step_game(p)
                if not ((sj.course_stars[10] & b2) and sj.level == 6 and sj.action == 0x1926):
                    continue
                sn2 = jc.dump_mutable(gen, g)
                for ef3, _, h3 in wdw_walks:
                    if wdw_done or (best_wdw_tail is not None and ef1 + ef2 + ef3 >= best_wdw_tail[0]):
                        continue
                    wdw_trials += 1
                    if wdw_trials % 300 == 0:
                        el = time.time() - t_wdw
                        print(f"    [WDW dial] trials={wdw_trials} ({wdw_trials/max(0.1,el):.1f}/s, {el:.1f}s) ord={ord_name} best={best_wdw_tail[0] if best_wdw_tail else None}", flush=True)
                    if wdw_hit_time is not None and (time.time() - wdw_hit_time) > 25.0:
                        wdw_done = True; break
                    jc.restore_mutable(gen, g, sn2); sj.refresh_base()
                    s3 = (h3[:-1] if sh3 == -1 else h3) + c3
                    for p in s3: g.step_game(p)
                    if not ((sj.course_stars[10] & b3) and sj.level == 6 and sj.action == 0x1926):
                        continue
                    r_exit = int(sj.rng)
                    slot = v91_slots.get(r_exit)
                    if slot is not None:
                        tot_ef = ef1 + ef2 + ef3 + int(slot["extra_frames"])
                        if wdw_hit_time is None:
                            wdw_hit_time = time.time()
                        if best_wdw_tail is None or tot_ef < best_wdw_tail[0]:
                            best_wdw_tail = (
                                tot_ef, ord_name,
                                [(n1, s1, u1, f"ef={ef1}"), (n2, s2, u2, f"ef={ef2}"), (n3, s3, u3, f"ef={ef3}")],
                                slot,
                            )
                            print(f"  [HIT V091!] trial={wdw_trials} ({time.time()-t_wdw:.1f}s) ord={ord_name} req={r_exit:#06x} ef=({ef1}+{ef2}+{ef3}+v91:{slot['extra_frames']}) = +{tot_ef}f!!", flush=True)
                            if tot_ef <= 55:
                                wdw_done = True; break
                if wdw_done: break
            if wdw_done: break

    assert best_wdw_tail is not None, f"STAGE D failed to hit V091 in {wdw_trials} trials!"
    _, ord_name, wdw_steps, v91_slot = best_wdw_tail
    jc.restore_mutable(gen, g, snap_after_87); sj.refresh_base()
    for nm, sq, uf, nt in wdw_steps:
        commit(nm, sq, uf, nt)
    v91_full = [jc.GamePad(*p) for p in v91_slot["hub_pads"]] + v91_course
    commit("V091_WDW_100c+S5", v91_full, 2089, f"EXACT_RNG req={v91_slot['req_l6a2_rng']} ef={v91_slot['extra_frames']} ord={ord_name}")

    # =========================================================================
    # SAVE & INDEPENDENT FRAME-0 CONTINUOUS JP WASM VERIFICATION!
    # =========================================================================
    out_m64 = OUT_DIR / "checkpoint2_2f_sl7_wdw7_onpace.m64"
    jc.save_m64(str(out_m64), hdr, compiled)
    fix_jp_m64_header(out_m64)

    print(f"\n=== Independent Frame-0 Continuous JP WASM Verification ({len(compiled):,}f) ===", flush=True)
    gv = gen.create_game()
    sv = jc.FastState(gv, jc.JP)
    _, ver_pads = jc.load_m64(str(out_m64))
    prefix_match = sum(1 for a, b in zip(pm2, ver_pads) if a == b)
    for p in ver_pads:
        gv.step_game(p)

    cs = sv.course_stars
    passed = (
        len(ver_pads) == len(compiled)
        and prefix_match == len(pm2)
        and int(sv.stars) == 98
        and int(cs[11]) == 0x7F  # TTM 7/7
        and int(cs[12]) == 0x3B  # THI 5/7 (S1,S2,S4,S5,S6; awaiting V077!)
        and int(cs[9])  == 0x7F  # SL 7/7 (ALL 7!)
        and int(cs[10]) == 0x7F  # WDW 7/7 (ALL 7!)
        and bool(int(sv.save_flags) & 0x02000000)  # 2F Toad!
        and int(sv.level) == 6 and int(sv.area) == 2 and int(sv.action) == 0x1926
    )
    seg_dur = len(compiled) - len(pm2)
    us_seg_ref = sum(v["us_f"] for v in visits_log if v["us_f"] is not None)
    seg_delta = seg_dur - us_seg_ref
    rep = {
        "out_m64": str(out_m64),
        "anchor_m64": str(ANCHOR_M64),
        "anchor_frames": len(pm2),
        "anchor_prefix_match": f"{prefix_match}/{len(pm2)}",
        "passed_frame0": passed,
        "total_frames": len(compiled),
        "segment_v074_v092_frames": seg_dur,
        "us_segment_ref_frames": us_seg_ref,
        "segment_delta_vs_us_f": seg_delta,
        "stars": int(sv.stars),
        "ttm_mask": f"0x{cs[11]:02x}",
        "thi_mask": f"0x{cs[12]:02x}",
        "sl_mask": f"0x{cs[9]:02x}",
        "wdw_mask": f"0x{cs[10]:02x}",
        "toad_2f": bool(int(sv.save_flags) & 0x02000000),
        "end_state": {
            "lv": int(sv.level),
            "area": int(sv.area),
            "act": f"0x{sv.action:x}",
            "pos": [round(float(x), 2) for x in sv.pos],
            "rng": f"0x{sv.rng:04x}",
            "gt": int(sv.gt),
        },
        "v081_dial_trials": sl_trials,
        "v091_dial_trials": wdw_trials,
        "elapsed_s": round(time.time() - t0, 1),
        "visits": visits_log,
    }
    rep_path = OUT_DIR / "checkpoint2_2f_sl7_wdw7_onpace_report.json"
    rep_path.write_text(json.dumps(rep, indent=2))
    print(
        f"VERIFIED={passed} | {len(compiled):,}f (seg={seg_dur:,}f vs US {us_seg_ref:,}f => {seg_delta:+d}f!!) | "
        f"stars={sv.stars} | TTM={rep['ttm_mask']} THI={rep['thi_mask']} SL={rep['sl_mask']}(7/7!) WDW={rep['wdw_mask']}(7/7!) | "
        f"L{sv.level}A{sv.area} act={sv.action:#x} rng={sv.rng:#06x} | elapsed={rep['elapsed_s']}s",
        flush=True,
    )

if __name__ == "__main__":
    main()
