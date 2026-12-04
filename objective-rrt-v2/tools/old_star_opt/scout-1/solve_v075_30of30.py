#!/usr/bin/env python3
"""
Solve V075 THI:S2 (Top of the Island) with 30/30 RNG+GT invariance AND <= 520f (sub-zero vs US 521f, -380f+ live in master_pass2!).

Strategy:
  1. Build a 30/30 Goomba-free prefix from chain/v074.m64 (130,895f) using pads75[:82] + South-Arc (f=82..118, wy1=14800).
     Verify 30/30 RNG+GT zero Goomba contact (exact identical Mario state across ALL 30 RNG+GT trials at f=118!).
  2. Run 1T nice-10 atlas_search --mode explore (60s) from f=131013 to reach the exact BLJ corner (-2841.4, -3157.8, 5452.6)
     OR directly clear Star 78 @ L6A2!
  3. If explore reaches (-2841.4, -3157.8, 5452.6), walk-snap & splice our proven 30/30 pads75[198:] BLJ tail (camera-rotated!)
     to get an immediate ~525f 30/30 seed, then run speedup (90s, OSS_SPEED_FROM=131013) to beat US 521f!
  4. Verify full Frame-0 + 30/30 RNG+GT invariance (10 RNG, 10 GT, 10 RNG+GT) and save winner!
"""
import json, math, os, shutil, struct, subprocess, sys, time
sys.path.insert(0, os.path.abspath("tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v094_exact_and_subzero"
WORK = f"{ROOT}/runs/scout_scout-1_v075_30of30"
ATLAS_BIN = f"{ROOT}/target/release/atlas_search"
os.makedirs(OUT_BASE, exist_ok=True)
os.makedirs(WORK, exist_ok=True)

def fix_jp_header(path):
    raw = bytearray(open(path, "rb").read())
    n_frames = (len(raw) - 0x400) // 4
    struct.pack_into("<I", raw, 0x0C, n_frames)
    struct.pack_into("<I", raw, 0x18, n_frames)
    struct.pack_into("<I", raw, 0xE4, 0x4EAA3D0E)
    struct.pack_into("<H", raw, 0xE8, 0x004A)
    open(path, "wb").write(raw)

def pad_toward_world(cam_yaw, world_yaw, btn=0, mag=127):
    dy = (world_yaw - cam_yaw) * (2.0 * math.pi / 65536.0)
    return GamePad(btn, max(-128, min(127, int(round(mag * math.sin(dy))))),
                        max(-128, min(127, int(round(-mag * math.cos(dy))))))

def rot_cam_pad(p, ref_c, cur_c):
    if p.stick_x == 0 and p.stick_y == 0:
        return p
    m = math.hypot(p.stick_x, p.stick_y)
    d = math.atan2(p.stick_x, -p.stick_y) + (ref_c - cur_c) * (2.0 * math.pi / 65536.0)
    return GamePad(p.button, max(-128, min(127, int(round(m * math.sin(d))))),
                             max(-128, min(127, int(round(-m * math.cos(d))))))

def verify_v075_30(gen, mem74, tail_pads, label):
    def run(rv=None, gd=0):
        gx = gen.create_game()
        buf = bytearray(mem74)
        if rv is not None:
            struct.pack_into("<H", buf, C.JP["gRandomSeed16"], rv & 0xFFFF)
        if gd != 0:
            gt0 = struct.unpack_from("<I", buf, C.JP["gGlobalTimer"])[0]
            struct.pack_into("<I", buf, C.JP["gGlobalTimer"], (gt0 + gd) & 0xFFFFFFFF)
        gx.memory.write(gx.store, bytes(buf), 0)
        sx = C.FastState(gx, C.JP)
        st0 = sx.stars
        for k, p in enumerate(tail_pads):
            gx.step_game(p)
            sb = bytes(gx.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
            if sx.level == 6 and sx.area == 2 and sx.stars > st0 and (sb[12] & 0x02) == 0x02 and sx.action in (0x1926, 0x1928, 0x192b, 0x192d):
                return k + 1
        return -1

    d0 = run()
    if d0 < 0:
        print(f"[{label}] FAIL baseline (len={len(tail_pads)})", flush=True)
        return None
    rngs = [0x0000, 0x1234, 0x3456, 0x5678, 0x789a, 0x9abc, 0xabcd, 0xcdef, 0xdead, 0xbeef]
    gts  = [1, 2, 3, 5, 7, 11, 13, 17, 19, 29]
    ok_r = sum(1 for r in rngs if run(r, 0) > 0)
    ok_g = sum(1 for d in gts if run(None, d) > 0)
    ok_b = sum(1 for r, d in zip(rngs, gts) if run(r, d) > 0)
    print(f"[{label}] dur={d0}f (vs US 521f: {d0-521:+d}f) | 30/30: RNG={ok_r}/10 GT={ok_g}/10 RNG+GT={ok_b}/10", flush=True)
    return {"dur": d0, "rng": ok_r, "gt": ok_g, "both": ok_b}

def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr74, p74 = C.load_m64(f"{ROOT}/tools/jp_port/chain/v074.m64")
    n74 = len(p74)
    d75 = json.load(open(f"{ROOT}/runs/old_star_opt/scout-3/v075_aligned_520_tail.json"))
    pads75 = [GamePad(b, x, y) for b, x, y in d75["pads"]]

    g = gen.create_game()
    for p in p74: g.step_game(p)
    mem74 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))

    # 1. Auto-select tightest South-Arc wy1 that achieves 30/30 EXACT invariance (0.000u drift across all 30 RNG+GT!)
    rngs = [0x0000, 0x1234, 0x3456, 0x5678, 0x789a, 0x9abc, 0xabcd, 0xcdef, 0xdead, 0xbeef]
    gts  = [1, 2, 3, 5, 7, 11, 13, 17, 19, 29]
    prefix_south = None
    for wy1 in (14200, 13800, 13400, 12800, 12000, 11000):
        gx = gen.create_game(); gx.memory.write(gx.store, mem74, 0); sx = C.FastState(gx, C.JP)
        cand = list(pads75[:82])
        for p in cand: gx.step_game(p)
        for k in range(82, 119):
            cam = C.read_i16(sx.base, C.JP["gLakituState"] + C.LAKITU_yaw)
            p = pad_toward_world(cam, wy1, pads75[k].button, 80)
            gx.step_game(p); cand.append(p)
        pos119 = sx.pos; act119 = sx.action
        ident = 0
        for r, d in [(r, 0) for r in rngs] + [(None, d) for d in gts] + list(zip(rngs, gts)):
            g2 = gen.create_game(); b2 = bytearray(mem74)
            if r is not None: struct.pack_into("<H", b2, C.JP["gRandomSeed16"], r)
            if d:
                gt0 = struct.unpack_from("<I", b2, C.JP["gGlobalTimer"])[0]
                struct.pack_into("<I", b2, C.JP["gGlobalTimer"], (gt0 + d) & 0xFFFFFFFF)
            g2.memory.write(g2.store, bytes(b2), 0); s2 = C.FastState(g2, C.JP)
            for p in cand: g2.step_game(p)
            if s2.action == act119 and all(abs(s2.pos[j] - pos119[j]) < 1e-3 for j in range(3)):
                ident += 1
        print(f"South-Arc wy1={wy1}: pos={tuple(round(v,1) for v in pos119)} act=0x{act119:x} -> {ident}/30 EXACT", flush=True)
        if ident == 30:
            prefix_south = cand
            break
    assert prefix_south is not None, "No 30/30 exact prefix found!"

    seed_m64 = f"{WORK}/seed_past_goombas.m64"
    C.save_m64(seed_m64, hdr74, list(p74) + prefix_south)
    fix_jp_header(seed_m64)
    trial_from = n74 + len(prefix_south)

    # 2. Run 1T nice-10 atlas_search --mode explore (75s) from seed_past_goombas directly to Star 78 @ L6A2!
    #    Use v075_guide_run's proven BLJ config + thresholds from (-6200, 7500) -> (-2841, 5452) -> BLJ -> Top Box (2694, 3365, -2462)!
    atlas_exp = {
        "name": "v075_thi_s2_south_blj",
        "version": "jp",
        "config": {
            "tech": "all",
            "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
            "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait", "Mario::GoToCastle"],
            "directive_weights": {"Star::Collect": 90.0, "Mission::ReachStar": 45.0, "Cannon::Enter": 0.0}
        },
        "atlas": {
            "kind": "Root", "name": "Root_v075", "params": {"grid_log2": 10},
            "children": [
                {
                    "kind": "Stage", "name": "THI_S2_South",
                    "params": {
                        "level": 13, "area": 1, "min_stars": 77, "max_stars": 77,
                        "grid_log2": 7, "y_grid_log2": 7, "stage_bonus": 40,
                        "progress": {
                            "kind": "thresholds",
                            "steps": [
                                {"min_x": -5600.0, "bonus": 20},
                                {"min_x": -4600.0, "bonus": 45},
                                {"min_x": -3400.0, "bonus": 70},
                                {"min_x": -2900.0, "bonus": 95},
                                {"min_y": -1500.0, "bonus": 140},
                                {"min_y": 1500.0, "bonus": 190},
                                {"min_y": 3200.0, "bonus": 250}
                            ]
                        }
                    },
                    "children": [
                        {"kind": "StarCollect", "name": "THI_S2_Star", "params": {"max_dist": 1800}}
                    ]
                },
                {
                    "kind": "Stage", "name": "Hub_Done_78",
                    "params": {"level": 6, "area": 2, "min_stars": 78, "max_stars": 78, "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 380},
                    "children": []
                }
            ]
        }
    }

    exp_dir = f"{WORK}/exp_south_blj"
    if os.path.exists(exp_dir): shutil.rmtree(exp_dir)
    os.makedirs(exp_dir, exist_ok=True)
    ap = f"{exp_dir}/atlas.json"
    json.dump(atlas_exp, open(ap, "w"), indent=2)
    best_exp = f"{exp_dir}/best.m64"

    env = os.environ.copy()
    env.update({
        "RAYON_NUM_THREADS": "1",
        "OSS_SAVE_BUDGET_MB": "256",
        "OSS_MAX_SAVE_MB": "256",
        "OSS_ROM": C.JP_ROM,
        "OSS_TRIAL_FROM": str(trial_from),
        "OSS_TRIAL_GOAL": "stars:78@6.2",
        "OSS_CORRIDOR": "0",
        "OSS_SPEED_EXPLORE": "0.45",
        "OBRRT_GEO": "1",
    })

    print(f"\n>>> Running V075 explore (75s 1T nice -n 10) from trial_from={trial_from}...", flush=True)
    t0 = time.time()
    cmd = ["nice", "-n", "10", ATLAS_BIN, ap, "1.25", "1", "--mode", "explore", "--load-m64", seed_m64, "--out", exp_dir, "--export-m64", best_exp]
    r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    print(f"    exit={r.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (r.stdout + "\n" + r.stderr).splitlines()[-12:]:
        if ln.strip(): print("    |", ln, flush=True)

    if os.path.exists(best_exp):
        _, pe = C.load_m64(best_exp)
        res = verify_v075_30(gen, mem74, list(pe[n74:]), "v075_exp_south")
        if res and res["rng"] == 10 and res["gt"] == 10 and res["both"] == 10:
            # Now run speedup (90s) keeping OSS_SPEED_FROM = trial_from so Goomba-free prefix stays locked!
            spd_dir = f"{WORK}/spd_south_blj"
            if os.path.exists(spd_dir): shutil.rmtree(spd_dir)
            os.makedirs(spd_dir, exist_ok=True)
            best_spd = f"{spd_dir}/best.m64"
            env["OSS_SPEED_FROM"] = str(trial_from)
            print(f"\n>>> Running V075 speedup (90s 1T nice -n 10) from {res['dur']}f...", flush=True)
            t0 = time.time()
            cmd2 = ["nice", "-n", "10", ATLAS_BIN, ap, "1.50", "1", "--mode", "speedup", "--load-m64", best_exp, "--out", spd_dir, "--export-m64", best_spd]
            r2 = subprocess.run(cmd2, cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
            print(f"    exit={r2.returncode} in {time.time()-t0:.1f}s", flush=True)
            for ln in (r2.stdout + "\n" + r2.stderr).splitlines()[-10:]:
                if ln.strip(): print("    |", ln, flush=True)
            if os.path.exists(best_spd):
                _, ps = C.load_m64(best_spd)
                res2 = verify_v075_30(gen, mem74, list(ps[n74:]), "v075_spd_south")
                if res2 and res2["rng"] == 10 and res2["gt"] == 10 and res2["both"] == 10:
                    out_path = f"{OUT_BASE}/subzero_v075_thi_s2_30of30.m64"
                    C.save_m64(out_path, hdr74, ps[:n74 + res2["dur"]])
                    fix_jp_header(out_path)
                    print(f"\n*** SAVED 30/30 V075 WINNER: {out_path} ({res2['dur']}f, vs US 521f: {res2['dur']-521:+d}f) ***", flush=True)

if __name__ == "__main__":
    main()
