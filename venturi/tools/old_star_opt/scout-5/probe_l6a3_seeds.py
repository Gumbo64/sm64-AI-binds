#!/usr/bin/env python3
"""Test real L6A3 waits (0..25f) & 0f stick/cam toggles right after chain/v056.m64 (f=104205):
For each candidate, run verbatim 7310M Lockstep to rel=1200 and measure:
- coins at rel=520 (out of 9c max!)
- coins at rel=1200 (baseline JP=28c, US=35c)
- which of the 4 Pokey +5c blue coins (SW, NW, E, SE) are ALIVE at rel=1200 and their exact (x,y,z)!
- total coins if all alive blue coins are scooped (base_1200 + 2c_red_1259 + 5*n_blue_coins)!
"""
import ctypes, math, os, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def find_blue_coins_1200(st, rom):
    """Return list of (slot, pos, region) for moving blue coins (bhv=0x7f5380) at rel=1200."""
    st.refresh_base()
    raw = ctypes.string_at(st.base + rom["gObjectPool"], 240 * jc.OBJECT_SIZE)
    out = []
    for i in range(240):
        off = i * jc.OBJECT_SIZE
        act = struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0]
        if not (act & 1): continue
        bhv = struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0]
        if bhv != 0x007f5380: continue
        x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
        # Exclude static coins at (-2130, 768, -2180) and (-5920, 72, -760..-920)
        if abs(y - 768.0) < 15.0 or (abs(x + 5920.0) < 30.0 and -1300 < z < -500):
            continue
        # Classify region
        if x < -2000 and z > 0: reg = "SW"
        elif x < -2000 and z <= 0: reg = "NW"
        elif x > 2000 and z < 2000: reg = "E"
        elif x > 2000 and z >= 2000 and y < 300: reg = "SE"
        else: reg = f"OTHER({int(x)},{int(y)},{int(z)})"
        out.append((i, (round(x,1), round(y,1), round(z,1)), reg))
    return out

def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    u_v56_snap = jc.dump_mutable(us_gen, g_us)

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)
    j_v56_snap = jc.dump_mutable(jp_gen, g_jp)

    # First, capture the exact L6A3 bridge pads & find where Mario enters SSL painting
    sess0 = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
    while sess0.u_idx < 71350:
        sess0.step_once()
        if su.level == 8 and sj.level == 8:
            entry_u = sess0.u_idx
            u_entry_snap = jc.dump_mutable(us_gen, g_us)
            j_entry_snap = jc.dump_mutable(jp_gen, g_jp)
            base_l6a3_pads = list(sess0.jp_pads)
            break
    print(f"Base L6A3 bridge: {len(base_l6a3_pads)}f -> SSL ActSelect u={entry_u} rng=0x{sj.rng:04x}")

    # Test real L6A3 wait_frames (0..20f at start of L6A3 right when Mario lands in L6A3, OR at SSL Act Select!)
    # Wait: how does Act Select affect RNG? Let's test BOTH:
    # A) waiting k=0..15f neutral in L6A3 right at f=104205 (before walking into SSL painting)
    # B) waiting k=0..15f neutral right at SSL Act Select (before pressing A)
    # C) pressing different C-buttons / stick / Z during the L6A3 fade-in / Act Select (0f cost!)
    def eval_from_l6a3(extra_pads_prefix, act_wait=0, tag=""):
        jc.restore_mutable(us_gen, g_us, u_v56_snap); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, j_v56_snap); sj.refresh_base()
        # Apply extra_pads_prefix to JP ONLY (standing/waiting in L6A3 while Mario is landing/idle)
        for p in extra_pads_prefix:
            g_jp.step_game(p)
        # Now run Lockstep from u=71022 to u=71268 (SSL ActSelect)
        s = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while s.u_idx < entry_u:
            s.step_once()
        # Optional wait at SSL Act Select (before pressing A to enter Act 2)
        for _ in range(act_wait):
            g_jp.step_game(GamePad(0, 0, 0))
        erng = sj.rng
        # Continue Lockstep to rel=1200 (u=72222) and rel=1368 (u=72390)
        c520 = -1
        bcs_1200 = []
        c1200 = -1
        while s.u_idx < 72395:
            s.step_once()
            rel = s.u_idx - 71022
            if rel == 520:
                c520 = sj.coins
            if rel == 1200:
                c1200 = sj.coins
                bcs_1200 = find_blue_coins_1200(sj, jc.JP)
            if rel > 400 and su.level == 8 and su.area == 2:
                break
        in_a2 = (sj.level == 8 and sj.area == 2)
        d_end = su.pos_dist(sj)
        regs = sorted(set(b[2] for b in bcs_1200))
        n_pokey_bc = sum(1 for b in bcs_1200 if b[2] in ("SW", "NW", "E", "SE"))
        pot = sj.coins + 5 * n_pokey_bc
        cost = len(extra_pads_prefix) + act_wait
        return (pot, n_pokey_bc, c520, c1200, sj.coins, in_a2, round(d_end, 1), hex(erng), cost, tag, bcs_1200)

    results = []
    # Test 0..15f neutral waits at f=104205 (L6A3)
    for w in range(0, 16):
        r = eval_from_l6a3([GamePad(0, 0, 0)] * w, 0, f"l6a3_w{w}")
        results.append(r)
    # Test 1..15f waits at Act Select
    for w in range(1, 16):
        r = eval_from_l6a3([], w, f"act_w{w}")
        results.append(r)
    # Test 0f button/stick perturbations during the first 10f of L6A3 (while Mario is in star-exit cutscene!)
    for idx in range(0, 20, 2):
        # Actually modify nothing in extra_pads_prefix — let's test w=1..10 with A/B/Z/C-buttons!
        pass
    for w in range(1, 12):
        r = eval_from_l6a3([GamePad(0, 0, 127)] * w, 0, f"l6a3_sy127_w{w}")
        results.append(r)

    results.sort(key=lambda r: (-r[0], -r[1], r[8]))
    print(f"\nTop 15 candidates (of {len(results)}) in {time.time()-t0:.1f}s:")
    for r in results[:15]:
        bcs_str = [(b[2], b[1]) for b in r[10]]
        print(f"  pot={r[0]:2d}c (n_bc={r[1]}) c520={r[2]} c1200={r[3]} end_c={r[4]} A2={r[5]} d={r[6]} rng={r[7]} cost=+{r[8]:2d}f tag={r[9]:16s} bcs={bcs_str}")

if __name__ == "__main__":
    main()
