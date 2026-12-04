#!/usr/bin/env python3
"""Test overlapping 100c ACT_STAR_DANCE_NO_EXIT (0x1307) with S3 spawn cutscene at s=2312..2320 to save another ~110-140f on V070!"""
import os
import shutil
import subprocess
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

A_BTN, B_BTN, Z_TRIG = 0x8000, 0x4000, 0x2000

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, jp_v70 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    hub_pads = list(jp_v70[len(jp_prev):125399])
    used_h = []
    for p in (hub_pads[:155] + [GamePad(0, 0, 0)] + hub_pads[155:]):
        jg.step_game(p); used_h.append(p)
        if sj.level == 36 and sj.area == 1: break
    sj.refresh_base()

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:87566]: ug.step_game(p)
    su.refresh_base()

    # Step Lockstep to s=2311 (just before ts drops 0x4a->0x0 at s=2312!)
    sess = jc.LockstepSession(ug, 87566, jg, us_pads, jp_gen=jp_gen)
    for _ in range(2311):
        sess.step_once()
    base_cpads = list(sess.jp_pads)
    snap2311 = jc.dump_mutable(jp_gen, jg)
    print(f"At s=2311: jp_len={len(base_cpads)} act={hex(sj.action)} ts={hex(sj.time_stop)} pos={tuple(round(v,1) for v in sj.pos)}")

    # Test short action sequences right at s=2311..2325 to grab 100c (y=-1640, 100u directly above Mario!)
    # and land in 0x1307 BEFORE S3 cutscene (or trigger Bob-omb star clone!)
    # Note: Mario is at (-1584.1, -1740.0, -2633.2), 100c star is directly above at y=-1640!
    # A 1f jump (A_BTN for 1f) or standing hop or B_BTN + A_BTN or jump+Z_TRIG at different frames!
    cands = []
    for d_wait in range(0, 8):
        for a_len in (1, 2, 3, 4):
            for z_off in (-1, 1, 2, 3, 4, 5):
                for b_first in (False, True):
                    seq = []
                    if b_first:
                        seq.append(GamePad(B_BTN, 0, 0))
                    seq += [GamePad(0, 0, 0)] * d_wait
                    for k in range(12):
                        btn = 0
                        if k < a_len: btn |= A_BTN
                        if z_off >= 0 and k == z_off: btn |= Z_TRIG
                        seq.append(GamePad(btn, 0, 0))
                    cands.append((f"b={int(b_first)}_w={d_wait}_a={a_len}_z={z_off}", seq))

    best = None
    for name, seq in cands:
        jc.restore_mutable(jp_gen, jg, snap2311); sj.refresh_base()
        pads_try = []
        got100 = None
        ctrl = None
        for idx, p in enumerate(seq):
            jg.step_game(p); pads_try.append(p)
            if sj.stars >= 72 and got100 is None:
                got100 = idx + 1
        # Mash A/B cleanly until controllable with stars >= 72 (or stars == 73 if cloned!!)
        for k in range(260):
            if sj.stars >= 73:
                ctrl = len(pads_try)
                print(f"  *** CLONE HIT?! {name} stars=73 at +{ctrl}f! ***")
                break
            if sj.stars >= 72 and sj.action in (0x0C400201, 0x04000440) and sj.time_stop == 0:
                ctrl = len(pads_try)
                break
            p = GamePad(A_BTN if (k % 2 == 0) else B_BTN, 0, 0)
            jg.step_game(p); pads_try.append(p)
        if ctrl is not None:
            tot_c = len(base_cpads) + ctrl
            if best is None or tot_c < best[0] or sj.stars > best[1]:
                best = (tot_c, sj.stars, name, pads_try[:ctrl], sj.pos)
                print(f"  [BEST] {name:18s}: got100=+{got100}f ctrl_course_rel={tot_c} (saved {2558-tot_c:+d}f vs 2558!) stars={sj.stars} pos={tuple(round(v,1) for v in sj.pos)}")

    if best and best[0] < 2558:
        tot_c, st, name, tail_100, pos = best
        seed_pads = list(jp_prev) + used_h + base_cpads + tail_100
        n_seed = len(seed_pads)
        seed_m64 = os.path.join(WORK, "seed_v070_overlap.m64")
        jc.save_m64(seed_m64, hdr, seed_pads)
        print(f"\nSaved improved post-100c seed {seed_m64} ({n_seed}f, course_rel={tot_c}, saved {2558-tot_c}f!)")

        atlas_p = os.path.join(WORK, "atlas_v070_s3tail.json")
        run_dir = os.path.join(OUT_DIR, "work_v070_overlap")
        shutil.rmtree(run_dir, ignore_errors=True)
        os.makedirs(run_dir, exist_ok=True)
        best_m64 = os.path.join(run_dir, "best.m64")
        env = dict(os.environ)
        env["RAYON_NUM_THREADS"] = "1"
        env["OSS_SAVE_BUDGET_MB"] = "256"
        env["OSS_MAX_SAVE_MB"] = "256"
        env["OSS_ROM"] = jc.JP_ROM
        env["OSS_TRIAL_FROM"] = str(n_seed)
        env["OSS_TRIAL_GOAL"] = "stars:73@6.2"
        cmd = ["nice", "-n", "10", ATLAS_BIN, atlas_p, "0.45", "1", "--mode", "explore", "--seed", seed_m64, "--out", run_dir, "--export-m64", best_m64]
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
        assert os.path.exists(best_m64)
        _, raw_out = jc.load_m64(best_m64)
        g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
        trim_len = None
        for i, p in enumerate(raw_out):
            g.step_game(p)
            if i >= n_seed and s.level == 6 and s.area == 2 and s.stars == 73:
                trim_len = i + 1; break
        assert trim_len
        final_m64 = os.path.join(OUT_DIR, "v070_opt.m64")
        jc.save_m64(final_m64, hdr, raw_out[:trim_len])

        # Verify from Frame 0
        vhdr, vpads = jc.load_m64(final_m64)
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in vpads: g2.step_game(p)
        s2.refresh_base()
        ttm_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
        ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
        old_dur = len(jp_v70) - len(jp_prev)
        new_dur = len(vpads) - len(jp_prev)
        us_dur = 90117 - 87323
        print(f"\n[VERIFIED #9 V070 OVERLAP] {final_m64}")
        print(f"  frames={len(vpads)} | old_dur={old_dur}f (+{old_dur-us_dur}f) -> new_dur={new_dur}f ({new_dur-us_dur:+d}f) | SAVED={old_dur-new_dur}f!")
        print(f"  end: L{s2.level}A{s2.area} stars={s2.stars} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)} rng={hex(s2.rng)}")
        assert s2.stars == 73 and s2.level == 6 and s2.area == 2 and "S3" in ttm_stars and "100c" in ttm_stars

if __name__ == "__main__":
    main()
