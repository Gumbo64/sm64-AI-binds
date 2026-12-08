#!/usr/bin/env python3
"""Quick 8s test: verify cheap (+0..+20f) dust walks for:
1. WDW (V089/V090/V092) using hub_to_l11[:-1] + course
2. THI Tiny (V076/V078/V080) from L6A2 0x192d [-4693, 2157, 1828]
3. V074 (Toad -> L13A2) RNG shifting from milestone2 end L6A2 0x1926 [-675, 1400, 3870]
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
import jp_core as jc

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
    return jc.GamePad(btn, int(max(-127, min(127, round(-mag * math.sin(rel))))), int(max(-127, min(127, round(mag * math.cos(rel))))))

def main():
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); sj = jc.FastState(g, jc.JP)

    # 1. WDW cheap dust walks from v090 end (140473f)
    _, p90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, p89 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))
    _, p92 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))
    v89_c = p89[139049 + 250:]
    v90_c = p90[139672 + 250:]
    v92_c = p92[140473 + 249:]

    for p in p90: g.step_game(p)
    snap_wdw = jc.dump_mutable(gen, g)
    r0 = sj.rng
    # Get pre_idle from V089[:157]
    v89_base = p89[139049 : 139049 + 250]
    idle_f = None
    for k, p in enumerate(v89_base):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201: idle_f = k + 1; break
    pre_idle = list(v89_base[:idle_f])
    jc.restore_mutable(gen, g, snap_wdw); sj.refresh_base()
    for p in pre_idle: g.step_game(p)
    snap_idle = jc.dump_mutable(gen, g)

    N = jc.GamePad(0, 0, 0)
    walks = {0: (0, [(p.button, p.stick_x, p.stick_y) for p in v89_base])}
    for wp_x, wp_z in [(-659, -250), (-600, 120), (-720, 120), (-540, 80), (-780, 80), (-580, 220), (-740, 220), (-659, 240)]:
        for d1 in range(0, 28, 2):
            for skid in (0, 4):
                jc.restore_mutable(gen, g, snap_idle); sj.refresh_base()
                seq = []
                for _ in range(d1):
                    p = steer_to(sj, wp_x, wp_z); g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                for _ in range(skid):
                    p = steer_to(sj, -659.0, 250.0); g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                entered = False
                for kf in range(110):
                    if sj.level == 11: entered = True; break
                    if sj.action == 0x1300: p = N
                    else:
                        btn = jc.A_BTN if (sj.pos[2] < 15.0 and abs(sj.pos[0] + 659.0) < 120.0 and sj.pos[1] <= 1204.0 and kf % 2 == 0) else 0
                        p = steer_to(sj, -659.0, -250.0, btn=btn)
                    g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                if not entered: continue
                hub = [(p.button, p.stick_x, p.stick_y) for p in pre_idle] + seq[:-1]
                ef = len(hub) - len(v89_base)
                if ef > 28: continue
                dt = rng_dist(r0, sj.rng)
                if dt not in walks or ef < walks[dt][0]:
                    walks[dt] = (ef, hub)

    # Verify each walk on V089 (and check unique exit RNGs!)
    ok_walks = []
    exit_rngs = set()
    for dt, (ef, hub) in sorted(walks.items(), key=lambda kv: (kv[1][0], kv[0])):
        jc.restore_mutable(gen, g, snap_wdw); sj.refresh_base()
        for pt in hub: g.step_game(jc.GamePad(*pt))
        for p in v89_c: g.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x08):
            ok_walks.append({"dt": dt, "extra_f": ef, "pads": hub})
            exit_rngs.add(int(sj.rng))
    print(f"1. WDW cheap walks: {len(ok_walks)}/{len(walks)} V089-verified (<=28f), {len(exit_rngs)} unique V089 exit RNGs! dts={[w['dt'] for w in ok_walks[:15]]}")
    # Also test same ok_walks on V090 and V092!
    v90_ok = 0; v92_ok = 0
    for w in ok_walks[:15]:
        for c_pads, bit, name in [(v90_c, 0x20, "v90"), (v92_c, 0x02, "v92")]:
            jc.restore_mutable(gen, g, snap_wdw); sj.refresh_base()
            # v92_c starts 1f earlier (249 vs 250), so trim 1f for v92? Let's check exact len!
            for pt in (w["pads"][:-1] if name == "v92" else w["pads"]): g.step_game(jc.GamePad(*pt))
            for p in c_pads: g.step_game(p)
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & bit):
                if name == "v90": v90_ok += 1
                else: v92_ok += 1
    print(f"   Same top-15 walks on V090: {v90_ok}/15, on V092: {v92_ok}/15")
    (ROOT / "runs/old_star_opt/scout-6/2f_onpace/wdw_cheap_dust_walks.json").write_text(json.dumps(ok_walks, indent=2))

    # 2. Test milestone2 -> small dust before V074 -> US V075 (520f)!
    _, pm2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    _, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)
    v74_s = p74[130152:]
    us_v75 = us_pads[91924 + 737 : 93181]  # 520f!

    g2 = gen.create_game(); sj2 = jc.FastState(g2, jc.JP)
    for p in pm2: g2.step_game(p)
    snap_m2 = jc.dump_mutable(gen, g2)
    # Find where V074 reaches ACT_IDLE in L6A2 AFTER getting Toad star (star_f ~ 401)
    for k, p in enumerate(v74_s):
        g2.step_game(p)
        if k > 420 and sj2.action == 0x0c400201:
            toad_idle_f = k + 1
            print(f"2. V074 reaches post-Toad ACT_IDLE at k={toad_idle_f} pos={[round(x,1) for x in sj2.pos]} sf_toad={bool(sj2.save_flags & 0x02000000)}")
            break
    # Check if inserting tiny dust/GP at m2 ACT_IDLE (before V074) hits US V075 (520f)!
    jc.restore_mutable(gen, g2, snap_m2); sj2.refresh_base()
    for k, p in enumerate(v74_s):
        g2.step_game(p)
        if sj2.action == 0x0c400201:
            m2_idle_f = k + 1
            print(f"   m2 reaches ACT_IDLE at k={m2_idle_f} pos={[round(x,1) for x in sj2.pos]} yaw={sj2.yaw}")
            break

if __name__ == "__main__":
    main()
