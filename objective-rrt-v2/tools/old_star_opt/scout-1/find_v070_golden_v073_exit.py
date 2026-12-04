#!/usr/bin/env python3
"""Ultra-fast +0f..+1f V070 S3==60 clone finder targeting V073 exit IDX in
@scout-6's #381 golden window [58,000 .. 64,200] (SUPER-JACKPOT:
  - Option B [59,200 .. 61,100]: ~-1,150f live save!
  - Option A [62,500 .. 64,200]: ~-1,060f live save!
Pre-filters by predicted V073 exit IDX BEFORE running crs_2255 (10x faster!).
"""
import json, math, os, struct, sys, time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge"))
import jp_core as C
import apply_v070_exact as V70
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge")
BASE72_M64 = os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace.m64")

def rng_step(r):
    if r == 0x560A:
        r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    r = (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return r & 0xFFFF

IDX = {}
_v = 0
for _i in range(65114):
    IDX[_v] = _i
    _v = rng_step(_v)

def is_super_jackpot(v73_idx):
    return (59200 <= v73_idx <= 61100) or (62500 <= v73_idx <= 64200)

def is_golden(v73_idx):
    return 58000 <= v73_idx <= 64200

def main():
    t0 = time.time()
    pkg = V70.load_package()
    _, base72 = C.load_m64(BASE72_M64)

    v66 = V70._to_pads(pkg["visits"]["V066"])
    v67 = V70._to_pads(pkg["visits"]["V067"])
    v68 = V70._to_pads(pkg["visits"]["V068"])
    v69_base = V70._to_pads(pkg["visits"]["V069"])
    v71_base = V70._to_pads(pkg["visits"]["V071"])
    v72_base = V70._to_pads(pkg["visits"]["V072"])
    v73_base = V70._to_pads(pkg["visits"]["V073"])
    crs_2255 = V70._to_pads(pkg["crs_prefix_2255"])
    us_s4 = V70._to_pads(pkg["us_s4"])
    tail_pads = V70._to_pads(pkg["tail_pads"])
    hub_variants = [(k, V70._to_pads(v)) for k, v in pkg["hub201_variants"].items()]

    v69_vars = [V70.apply_hub_dust_count(v69_base, k) for k in range(9)]
    v71_vars = [V70.apply_hub_dust_count(v71_base, k) for k in range(9)]
    v72_vars = [V70.apply_hub_dust_count(v72_base, k) for k in range(9)]

    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    g_crs = gen.create_game()
    sj_crs = C.FastState(g_crs, C.JP)

    for p in base72 + v66 + v67 + v68:
        g.step_game(p)
    mem_len = g.memory.data_len(g.store)
    snap_68 = bytes(g.memory.read(g.store, 0, mem_len))
    print(f"V068 exit: st={sj.stars} rng={hex(sj.rng)} (IDX={IDX[sj.rng]}) gt={sj.gt} ({time.time()-t0:.1f}s)")

    # Measure exact RNG tick advances of V071, V072, V073, and V070!
    def measure_ticks(pads):
        g.memory.write(g.store, snap_68, 0)
        r0 = IDX[sj.rng]
        for p in pads: g.step_game(p)
        return (IDX[sj.rng] - r0) % 65114

    dt_v71 = measure_ticks(v71_vars[0])
    dt_v72 = measure_ticks(v72_vars[0])
    dt_v73 = measure_ticks(v73_base)
    # Measure V070 exact tick advance on 0xca25 (known 42989 -> 0x7939 -> 0x50af)
    dt_v70 = (IDX[0x7939] - IDX[0xCA25]) % 65114
    dt_v73_after_v70 = (IDX[0x50AF] - IDX[0x7939]) % 65114
    print(f"Exact tick deltas: V71={dt_v71} V72={dt_v72} V73={dt_v73} V70(ca25)={dt_v70} V73_after_V70={dt_v73_after_v70}")

    # Initialize g_crs mutable snapshot once at L36A2 entry
    g.memory.write(g.store, snap_68, 0)
    for p in v69_vars[0] + hub_variants[0][1]: g.step_game(p)
    snap_l36_init = bytes(g.memory.read(g.store, 0, mem_len))
    snap_l36_mut = C.dump_mutable(gen, g)
    g_crs.memory.write(g_crs.store, snap_l36_init, 0)

    # Check if V70 tick delta varies across 0x5f6b & 0x8ecc too!
    for nm, rv, s4l in [("0x5f6b", 0x5F6B, us_s4), ("0x8ecc", 0x8ECC, V70._to_pads(pkg["verified_slots"][2]["s4"]))]:
        C.restore_mutable(gen, g_crs, snap_l36_mut)
        C.write_bytes(g_crs, C.JP["gRandomSeed16"], struct.pack("<H", rv))
        C.write_bytes(g_crs, C.JP["gGlobalTimer"], struct.pack("<I", 94011))
        for p in crs_2255 + s4l + tail_pads[:2607-2259]: g_crs.step_game(p)
        dt = (IDX[sj_crs.rng] - IDX[rv]) % 65114
        print(f"  V70({nm}): entry_IDX={IDX[rv]} -> exit={hex(sj_crs.rng)} (IDX={IDX[sj_crs.rng]}) dt={dt}")

    # Expected post-V070 tick shift depending on which of V71/V72 remain after V070!
    def pred_v73_idx(entry_rng, used_set):
        # Allow ±2500t margin since V70 rng advance varies slightly (~1000-2000t) with Goomba/Monty/FlyGuy
        post = dt_v70 + dt_v73_after_v70
        if "V71" not in used_set:
            post += dt_v71
        if "V72" not in used_set:
            post += dt_v72
        return (IDX[entry_rng] + post) % 65114

    def in_prefilter(entry_rng, used_set):
        # Generous ±2500t around [58000..64200] -> [55500..65113] or [0..1600]
        p = pred_v73_idx(entry_rng, used_set)
        return (55500 <= p <= 65113) or (p <= 1600)

    tested = set()
    hits = []
    n_entries = 0
    n_prefiltered = 0
    n_crs = 0
    n_near = 0

    def run_pre_list(stage_name, pre_list, time_limit=55.0):
        nonlocal n_entries, n_prefiltered, n_crs, n_near
        print(f"{stage_name}: {len(pre_list)} states (entries={n_entries} pre={n_prefiltered} crs={n_crs} hits={len(hits)} {time.time()-t0:.1f}s)...")
        for pre_spec, snap_pre in pre_list:
            used_set = {vt for vt, _ in pre_spec}
            for k69 in range(9):
                g.memory.write(g.store, snap_pre, 0)
                for p in v69_vars[k69]: g.step_game(p)
                if not (sj.level == 6 and sj.action == 0x1928 and (sj.course_stars[11] & 0x02)):
                    continue
                snap_69 = bytes(g.memory.read(g.store, 0, mem_len))
                for hname, hpads in hub_variants:
                    g.memory.write(g.store, snap_69, 0)
                    for p in hpads: g.step_game(p)
                    if (sj.level, sj.area) != (36, 2):
                        continue
                    erng, egt = sj.rng, sj.gt
                    n_entries += 1
                    if not in_prefilter(erng, used_set):
                        continue
                    n_prefiltered += 1
                    for act_delay in (0, 1):
                        key = (erng, (egt + act_delay) % 2)
                        if key in tested:
                            continue
                        tested.add(key)
                        n_crs += 1
                        C.restore_mutable(gen, g_crs, snap_l36_mut)
                        C.write_bytes(g_crs, C.JP["gRandomSeed16"], struct.pack("<H", erng))
                        C.write_bytes(g_crs, C.JP["gGlobalTimer"], struct.pack("<I", egt + act_delay))
                        for p in crs_2255: g_crs.step_game(p)
                        if sj_crs.coins < 99 or V70._held_idx(sj_crs) != 60:
                            continue
                        d_fg, fpos = V70._nearest_flyguy(sj_crs)
                        if d_fg > 195.0 or fpos is None:
                            continue
                        n_near += 1
                        # Verify real ZERO-RAM-WRITE S3==60 clone + post visits + exact V073 exit IDX!
                        g.memory.write(g.store, snap_69, 0)
                        for p in hpads: g.step_game(p)
                        snap_real_e = bytes(g.memory.read(g.store, 0, mem_len))
                        res = V70._find_s4_for_entry(gen, g, sj, snap_real_e, crs_2255, us_s4, tail_pads, act_delay=act_delay)
                        if res is None:
                            continue
                        mname, s4_pads, crs_len, einfo = res
                        crs_use = V70.delay_crs_act_select(crs_2255, act_delay)
                        v70_pads = hpads + crs_use + s4_pads + tail_pads[: crs_len - len(crs_use) - 4]
                        # Run remaining visits to get EXACT V073 exit IDX!
                        post_spec = []
                        if "V71" not in used_set: post_spec.append(("V71", 0))
                        if "V72" not in used_set: post_spec.append(("V72", 0))
                        post_spec.append(("V73", 0))
                        g.memory.write(g.store, snap_68, 0)
                        for vt, vk in pre_spec:
                            for p in (v71_vars[vk] if vt == "V71" else v72_vars[vk]): g.step_game(p)
                        for p in v69_vars[k69]: g.step_game(p)
                        for p in v70_pads: g.step_game(p)
                        snap_after_v70 = bytes(g.memory.read(g.store, 0, mem_len))
                        # Try k_post = 0 first (and if post has V71/V72, try k=0..8 to tune exit_idx!)
                        for p in (v71_vars[0] if "V71" not in used_set else []): g.step_game(p)
                        for p in (v72_vars[0] if "V72" not in used_set else []): g.step_game(p)
                        for p in v73_base: g.step_game(p)
                        if not (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and not sj.in_save_menu() and sj.course_stars[11] == 0x7F):
                            continue
                        v73_rng = sj.rng
                        v73_idx = IDX[v73_rng]
                        v73_gt = sj.gt
                        tier = "SUPER_JACKPOT" if is_super_jackpot(v73_idx) else ("GOLDEN" if is_golden(v73_idx) else "OUTSIDE")
                        rec = {
                            "tier": tier,
                            "pre_spec": pre_spec,
                            "post_spec": post_spec,
                            "k69": k69,
                            "hub201_var": hname,
                            "act_delay": act_delay,
                            "entry_rng": erng,
                            "entry_rng_hex": hex(erng),
                            "entry_idx": IDX[erng],
                            "gt_parity": (egt + act_delay) % 2,
                            "mode": mname,
                            "s4": [[p.button, p.stick_x, p.stick_y] for p in s4_pads],
                            "crs_len": crs_len,
                            "v070_len": len(v70_pads),
                            "v73_exit_rng": hex(v73_rng),
                            "v73_exit_idx": v73_idx,
                            "v73_exit_gt": v73_gt,
                        }
                        hits.append(rec)
                        print(f"*** [{tier}] pre={pre_spec} k69={k69} {hname} d={act_delay} V070={len(v70_pads)}f entry={hex(erng)}({IDX[erng]}) mode={mname} -> V073_EXIT={hex(v73_rng)} (IDX={v73_idx}) ({time.time()-t0:.1f}s) ***")
                        if tier == "SUPER_JACKPOT" and act_delay == 0:
                            return True
                    if time.time() - t0 > time_limit and any(h["tier"] in ("SUPER_JACKPOT", "GOLDEN") for h in hits):
                        return True
            if time.time() - t0 > time_limit and any(h["tier"] in ("SUPER_JACKPOT", "GOLDEN") for h in hits):
                return True
        return False

    # Stage 1: NONE (1)
    if not run_pre_list("Stage 1 (NONE)", [([], snap_68)]):
        # Stage 2: V71(0..8)
        s2 = []
        for k71 in range(9):
            g.memory.write(g.store, snap_68, 0)
            for p in v71_vars[k71]: g.step_game(p)
            if sj.level == 6 and sj.action == 0x1926:
                s2.append(([("V71", k71)], bytes(g.memory.read(g.store, 0, mem_len))))
        if not run_pre_list("Stage 2 (V71)", s2):
            # Stage 3: V72(0..8)
            s3 = []
            for k72 in range(9):
                g.memory.write(g.store, snap_68, 0)
                for p in v72_vars[k72]: g.step_game(p)
                if sj.level == 6 and sj.action == 0x1926:
                    s3.append(([("V72", k72)], bytes(g.memory.read(g.store, 0, mem_len))))
            if not run_pre_list("Stage 3 (V72)", s3):
                # Stage 4: V71(0..8) -> V72(0..8) (all 81!)
                s4 = []
                for pre71, snap71 in s2:
                    for k72 in range(9):
                        g.memory.write(g.store, snap71, 0)
                        for p in v72_vars[k72]: g.step_game(p)
                        if sj.level == 6 and sj.action == 0x1926:
                            s4.append((pre71 + [("V72", k72)], bytes(g.memory.read(g.store, 0, mem_len))))
                if not run_pre_list("Stage 4 (V71->V72)", s4):
                    # Stage 5: V72(0..8) -> V71(0..8) (all 81!)
                    s5 = []
                    for pre72, snap72 in s3:
                        for k71 in range(9):
                            g.memory.write(g.store, snap72, 0)
                            for p in v71_vars[k71]: g.step_game(p)
                            if sj.level == 6 and sj.action == 0x1926:
                                s5.append((pre72 + [("V71", k71)], bytes(g.memory.read(g.store, 0, mem_len))))
                    run_pre_list("Stage 5 (V72->V71)", s5, time_limit=95.0)

    out_path = os.path.join(OUT_DIR, "golden_v073_hits.json")
    with open(out_path, "w") as f:
        json.dump({"hits": hits, "entries": n_entries, "prefiltered": n_prefiltered, "crs": n_crs, "near": n_near}, f, indent=2)
    print(f"DONE in {time.time()-t0:.1f}s: entries={n_entries} prefiltered={n_prefiltered} crs={n_crs} near={n_near} hits={len(hits)}")

if __name__ == "__main__":
    main()
