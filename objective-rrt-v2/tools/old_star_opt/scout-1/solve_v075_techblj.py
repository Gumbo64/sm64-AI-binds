#!/usr/bin/env python3
"""
V075 THI:S2 30/30 RNG+GT solver using seed_past_goombas.m64 (30/30 EXACT Goomba-free!)
+ star120_jp.json's TechThiBlj + TechHyperWalk facets (1T nice -n 10).
"""
import json, os, shutil, struct, subprocess, sys, time
sys.path.insert(0, os.path.abspath("tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_BASE = f"{ROOT}/runs/old_star_opt/scout-1/v094_exact_and_subzero"
WORK = f"{ROOT}/runs/scout_scout-1_v075_30of30"
ATLAS_BIN = f"{ROOT}/target/release/atlas_search"
SEED_M64 = f"{WORK}/seed_past_goombas.m64"

def fix_jp_header(path):
    raw = bytearray(open(path, "rb").read())
    n_frames = (len(raw) - 0x400) // 4
    struct.pack_into("<I", raw, 0x0C, n_frames)
    struct.pack_into("<I", raw, 0x18, n_frames)
    struct.pack_into("<I", raw, 0xE4, 0x4EAA3D0E)
    struct.pack_into("<H", raw, 0xE8, 0x004A)
    open(path, "wb").write(raw)

def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr74, p74 = C.load_m64(f"{ROOT}/tools/jp_port/chain/v074.m64")
    n74 = len(p74)
    _, pseed = C.load_m64(SEED_M64)
    trial_from = len(pseed)

    # Build atlas with TechThiBlj + TechHyperWalk + StarCollect + Hub_Done_78!
    atlas = {
        "name": "v075_thi_s2_techblj",
        "version": "jp",
        "config": {
            "tech": "all",
            "tech_explore": "all,-movement,hyperwalk,blj,safeland,fastexit,bljany",
            "exclude_directives": ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait", "Mario::GoToCastle"],
            "directive_weights": {
                "Star::Collect": 90.0,
                "Mission::ReachStar": 45.0,
                "Tech::ThiBlj": 55.0,
                "Tech::HyperWalk": 30.0,
                "Cannon::Enter": 0.0
            }
        },
        "atlas": {
            "kind": "Root", "name": "Root_v075", "params": {"grid_log2": 10},
            "children": [
                {
                    "kind": "Stage", "name": "THI_S2_TechBlj",
                    "params": {
                        "level": 13, "area": 1, "min_stars": 77, "max_stars": 77,
                        "grid_log2": 8, "y_grid_log2": 8, "stage_bonus": 60,
                        "progress": {
                            "kind": "thresholds",
                            "steps": [
                                {"min_x": -5200.0, "bonus": 20},
                                {"min_x": -3800.0, "bonus": 45},
                                {"min_x": -2900.0, "bonus": 80},
                                {"min_y": -1500.0, "bonus": 140},
                                {"min_y": 1500.0, "bonus": 200},
                                {"min_y": 3200.0, "bonus": 270}
                            ]
                        }
                    },
                    "children": [
                        {"kind": "TechThiBlj", "name": "THIBljSites", "params": {"grid_log2": 8}},
                        {"kind": "TechHyperWalk", "name": "THIHyperWalk", "params": {"min_speed": 100.0, "speed_step": 75.0, "grid_log2": 9, "yaw_sectors": 8}},
                        {"kind": "StarCollect", "name": "THI_S2_Star", "params": {"step": 600, "max_dist": 1800, "emit_pos": False}}
                    ]
                },
                {
                    "kind": "Stage", "name": "Hub_Done_78",
                    "params": {"level": 6, "area": 2, "min_stars": 78, "max_stars": 78, "grid_log2": 9, "y_grid_log2": 9, "stage_bonus": 400},
                    "children": []
                }
            ]
        }
    }

    exp_dir = f"{WORK}/exp_techblj"
    if os.path.exists(exp_dir): shutil.rmtree(exp_dir)
    os.makedirs(exp_dir, exist_ok=True)
    ap = f"{exp_dir}/atlas.json"
    json.dump(atlas, open(ap, "w"), indent=2)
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

    print(f">>> Running V075 TechThiBlj explore (90s 1T nice -n 10) from trial_from={trial_from}...", flush=True)
    t0 = time.time()
    cmd = ["nice", "-n", "10", ATLAS_BIN, ap, "1.50", "1", "--mode", "explore", "--load-m64", SEED_M64, "--out", exp_dir, "--export-m64", best_exp]
    r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    print(f"    exit={r.returncode} in {time.time()-t0:.1f}s", flush=True)
    for ln in (r.stdout + "\n" + r.stderr).splitlines()[-12:]:
        if ln.strip(): print("    |", ln, flush=True)

    if os.path.exists(best_exp):
        _, pe = C.load_m64(best_exp)
        g = gen.create_game(); s = C.FastState(g, C.JP)
        for p in p74: g.step_game(p)
        mem74 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
        st0 = s.stars
        for p in pe[n74:]: g.step_game(p)
        print(f"    best_exp end (dur={len(pe)-n74}f): L{s.level}A{s.area} act=0x{s.action:x} st={s.stars} pos={tuple(round(x,1) for x in s.pos)}", flush=True)
        if s.level == 6 and s.stars > st0:
            # Verify 30/30 RNG+GT!
            tail = list(pe[n74:])
            rngs = [0x0000, 0x1234, 0x3456, 0x5678, 0x789a, 0x9abc, 0xabcd, 0xcdef, 0xdead, 0xbeef]
            gts  = [1, 2, 3, 5, 7, 11, 13, 17, 19, 29]
            def run(rv=None, gd=0):
                gx = gen.create_game(); buf = bytearray(mem74)
                if rv is not None: struct.pack_into("<H", buf, C.JP["gRandomSeed16"], rv)
                if gd:
                    gt0 = struct.unpack_from("<I", buf, C.JP["gGlobalTimer"])[0]
                    struct.pack_into("<I", buf, C.JP["gGlobalTimer"], (gt0 + gd) & 0xFFFFFFFF)
                gx.memory.write(gx.store, bytes(buf), 0); sx = C.FastState(gx, C.JP)
                for k, p in enumerate(tail):
                    gx.step_game(p)
                    sb = bytes(gx.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
                    if sx.level == 6 and sx.area == 2 and sx.stars > st0 and (sb[12] & 0x02) == 0x02 and sx.action in (0x1926, 0x1928, 0x192b, 0x192d):
                        return k + 1
                return -1
            d0 = run()
            ok_r = sum(1 for r in rngs if run(r, 0) > 0)
            ok_g = sum(1 for d in gts if run(None, d) > 0)
            ok_b = sum(1 for r, d in zip(rngs, gts) if run(r, d) > 0)
            print(f"    [V075 TechThiBlj] dur={d0}f (vs US 521f: {d0-521:+d}f) | 30/30: RNG={ok_r}/10 GT={ok_g}/10 RNG+GT={ok_b}/10", flush=True)
            if ok_r == 10 and ok_g == 10 and ok_b == 10:
                out_p = f"{OUT_BASE}/subzero_v075_thi_s2_30of30.m64"
                C.save_m64(out_p, hdr74, pe[:n74 + d0])
                fix_jp_header(out_p)
                print(f"    *** SAVED 30/30 V075: {out_p} ({d0}f) ***", flush=True)

if __name__ == "__main__":
    main()
