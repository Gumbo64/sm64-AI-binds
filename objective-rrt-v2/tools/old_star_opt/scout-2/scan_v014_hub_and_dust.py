#!/usr/bin/env python3
"""Fast 15s scan: find REAL L6A1 hub variations (hub <= 322f, <= +26f vs US 296f!) that pass
slot 84 pushing wall (rel=142) at <2.5u, then sweep our 18 dust-dial frames (r=351..820) on each
passing hub to check for:
  1. Verbatim c=100 at rel=1131 -> INSTANT <= +25f V014!!
  2. BC#2 within <200u of RC#8 (1277, 2600, 1350) -> EXACT US 4-frame single-cutscene overlap -> <= +30f V014!!
"""
import math
import os
import random
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800
    base_hub = list(seed1075[len(v13):jp_entry])  # 304f hub
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1150)]

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in v13: g.step_game(p)
    snap_v13 = jc.dump_mutable(jp_gen, g)

    # Get reference pos at rel=160 and rel=827 on base_hub
    for p in base_hub: g.step_game(p)
    base_rng0 = s.rng
    for r in range(160): g.step_game(base_course[r])
    ref_pos160 = s.pos
    for r in range(160, 827): g.step_game(base_course[r])
    ref_pos827 = s.pos

    # Snapshot at hub[156] (first idle frame in L6A1 WF room: pos=(256,-306,-4226), rng=0x3535!)
    jc.restore_mutable(jp_gen, g, snap_v13)
    for i in range(156): g.step_game(base_hub[i])
    snap_h156 = jc.dump_mutable(jp_gen, g)

    # Generate 450+ diverse real L6A1 painting entries (hub <= 324f) by varying run/crouch-slide/spin/skid/jump!
    # After painting trigger (a==0x1300), auto-mash Act Select into L24A1!
    rng = random.Random(2026)
    seen_rng0 = {base_rng0}
    passing_hubs = []

    print("Scanning real L6A1 WF-room entries (h[156..]) for slot84-passing rng0s...", flush=True)
    for trial in range(1800):
        jc.restore_mutable(jp_gen, g, snap_h156)
        used = []
        # Diverse dust-generating approach: optional spin/dive/slide/walk to span 300+ unique rng0s!
        pre_mode = trial % 5
        if pre_mode == 1:
            # Brief sideways run + skid back (huge dust RNG variation!)
            d_len = rng.randint(3, 14)
            ang = rng.uniform(0, 2 * math.pi)
            sx0, sy0 = int(math.cos(ang) * 127), int(math.sin(ang) * 127)
            for _ in range(d_len):
                p = GamePad(0, sx0, sy0); g.step_game(p); used.append(p)
            for _ in range(rng.randint(2, 6)):
                p = GamePad(0, -sx0, -sy0); g.step_game(p); used.append(p)
        elif pre_mode == 2:
            # Dive + rollout!
            for _ in range(rng.randint(2, 6)):
                p = GamePad(0, -48, 120); g.step_game(p); used.append(p)
            p = GamePad(0x4000, -48, 120); g.step_game(p); used.append(p)
            for _ in range(rng.randint(4, 12)):
                p = GamePad(0, -48, 120); g.step_game(p); used.append(p)
            p = GamePad(0x8000, -48, 120); g.step_game(p); used.append(p)
        elif pre_mode == 3:
            # Crouch-slide early + jump!
            for _ in range(rng.randint(1, 10)):
                p = GamePad(0, rng.choice([-100, -48, 48, 100]), rng.choice([60, 120, -60])); g.step_game(p); used.append(p)
            for _ in range(rng.randint(2, 12)):
                p = GamePad(0x2000, -48, 120); g.step_game(p); used.append(p)
        elif pre_mode == 4:
            # Ground-pound (spawns 16 stars = huge RNG jump!)
            for k in range(3):
                p = GamePad(0x8000, 0, 0); g.step_game(p); used.append(p)
            for k in range(2):
                p = GamePad(0x2000, 0, 0); g.step_game(p); used.append(p)
            for k in range(rng.randint(16, 22)):
                p = GamePad(0, 0, 0); g.step_game(p); used.append(p)
        # Now steer cleanly straight into WF painting at (256, -306, -4538)!
        slide1 = rng.randint(0, 10)
        for k in range(35):
            if s.action == 0x1300: break
            dx, dz = 256.0 - s.pos[0], -4560.0 - s.pos[2]
            rel = math.atan2(dx, dz) - s.lakitu_yaw * (2.0 * math.pi / 65536.0)
            sx, sy = math.sin(rel), -math.cos(rel)
            m = max(abs(sx), abs(sy), 1e-9)
            ix, iy = max(-128, min(127, int(round(sx / m * 127)))), max(-128, min(127, int(round(sy / m * 127))))
            if s.pos[2] < -4420.0:
                btn = 0x8000 if (k % 10 < 6) else 0
            elif k < slide1 and s.pos[2] < -4300.0:
                btn = 0x2000
            else:
                btn = 0
            p = GamePad(btn, ix, iy); g.step_game(p); used.append(p)
        if s.action != 0x1300 or 156 + len(used) > 228:
            continue
        # Step through painting fade + Act Select until L24A1!
        for p in list(base_hub[184:]) + [GamePad(0, 0, 0)] * 12:
            g.step_game(p); used.append(p)
            if s.level == 24 and s.area == 1:
                break
        if not (s.level == 24 and s.area == 1) or 156 + len(used) > 350:
            continue
        r0 = s.rng
        if r0 in seen_rng0:
            continue
        seen_rng0.add(r0)
        sn_rel0 = jc.dump_mutable(jp_gen, g)
        for r in range(160): g.step_game(base_course[r])
        dm160 = math.dist(s.pos, ref_pos160)
        if dm160 < 2.5 and s.coins == 5:
            hlen = 156 + len(used)
            passing_hubs.append((hlen, f"t{trial}_m{pre_mode}", r0, base_hub[:156] + used, sn_rel0))
            print(f"  PASS slot84! hub={hlen}f (t{trial}_m{pre_mode}) rng0=0x{r0:04x} dm160={dm160:.2f}u", flush=True)
            if len(passing_hubs) >= 12:
                break

    print(f"Found {len(passing_hubs)} NEW slot84-passing real hubs out of {len(seen_rng0)} unique rng0s ({time.time()-t0:.1f}s)!", flush=True)

    # Now sweep our 18 dust-dial frames on each passing hub!
    dial_specs = [
        (351, 0.75), (352, 0.50), (353, 0.75), (356, 0.75), (357, 0.75),
        (359, 0.75), (361, 0.75), (364, 0.50), (367, 0.75), (370, 0.50),
        (499, 0.75), (597, 0.75), (743, 0.50),
        (814, 0.50), (815, 0.88), (817, 0.75), (819, 0.50), (820, 0.88),
    ]
    dial_pads = {r0: GamePad(base_course[r0].button, int(base_course[r0].stick_x * sc), int(base_course[r0].stick_y * sc))
                 for r0, sc in dial_specs}
    subsets = [[]] + [[x[0]] for x in dial_specs] + [sorted(rng.sample([x[0] for x in dial_specs], rng.randint(2, 16))) for _ in range(100)]

    best_hits = []
    for hlen, label, r0, hpads, sn_rel0 in passing_hubs:
        jc.restore_mutable(jp_gen, g, sn_rel0)
        for r in range(350): g.step_game(base_course[r])
        sn350 = jc.dump_mutable(jp_gen, g)
        seen827 = set()
        for chosen in subsets:
            active = {r0: dial_pads[r0] for r0 in chosen}
            jc.restore_mutable(jp_gen, g, sn350)
            for r in range(350, 827):
                g.step_game(active.get(r, base_course[r]))
            r827 = s.rng
            if r827 in seen827 or s.coins != 64:
                continue
            seen827.add(r827)
            g.step_game(base_course[827])
            bc2_sl = None
            for o in jc.scan_jp_objects(s):
                if o["bhv"] == 0x7f5380 and math.hypot(o["pos"][0] - 689, o["pos"][2] - 1845) < 120:
                    bc2_sl = o["slot"]; break
            for r in range(828, 1133): g.step_game(base_course[r])
            if s.level != 24 or s.red_coins < 7: continue
            bcs = {o["slot"]: o["pos"] for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380}
            if s.coins >= 100 and s.red_coins == 8:
                print(f"  *** JACKPOT VERBATIM c=100!! hub={hlen}f ({label}) ch={chosen} rng827=0x{r827:04x} ***", flush=True)
                mod = [active.get(r, base_course[r]) for r in range(1075)]
                jc.save_m64(os.path.join(WORK, "seed_v014_jackpot100.m64"), hdr, list(v13) + hpads + mod)
                return
            if bc2_sl in bcs and bcs[bc2_sl][1] > 2350.0:
                p2 = bcs[bc2_sl]
                d_rc8 = math.hypot(p2[0] - 1277.0, p2[2] - 1350.0)
                other = [pos for sl, pos in bcs.items() if sl != bc2_sl and pos[1] > 2350.0]
                bc1_ok = (s.coins >= 93) or bool(other)
                if d_rc8 < 350.0 and bc1_ok:
                    print(f"  *** GREAT OVERLAP HIT!! hub={hlen}f ({label}) d_rc8={d_rc8:.1f}u p2={tuple(round(x,1) for x in p2)} c={s.coins} other={other} ch={chosen} ***", flush=True)
                    best_hits.append((d_rc8 + (hlen - 304) * 5.0, hlen, label, chosen, p2, other, hpads, active))
            elif bc2_sl is not None and bc2_sl not in bcs and s.coins >= 95:
                other = [pos for sl, pos in bcs.items() if pos[1] > 2350.0]
                if other:
                    print(f"  *** AUTO BC#2 + BC#1 ON DECK!! hub={hlen}f ({label}) c={s.coins} other={other} ch={chosen} ***", flush=True)
                    best_hits.append((40.0 + (hlen - 304) * 5.0, hlen, label, chosen, (1338, 2448, 1423), other, hpads, active))

    best_hits.sort(key=lambda x: x[0])
    print(f"Done in {time.time()-t0:.1f}s: {len(best_hits)} great overlap hits!", flush=True)
    if best_hits:
        sc, hlen, label, ch, p2, other, hpads, active = best_hits[0]
        mod = [active.get(r, base_course[r]) for r in range(1075)]
        out_p = os.path.join(WORK, "seed_v014_overlap_jackpot.m64")
        jc.save_m64(out_p, hdr, list(v13) + hpads + mod)
        print(f"Saved {out_p}: hub={hlen}f ({label}) p2={p2} other={other} ch={ch}", flush=True)


if __name__ == "__main__":
    main()
