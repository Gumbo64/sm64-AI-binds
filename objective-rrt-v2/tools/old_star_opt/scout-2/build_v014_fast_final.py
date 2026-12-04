#!/usr/bin/env python3
"""Build fast V014 WF:100c+S4 from seed_v014_best_rel1075.m64 ([743, 814] dust-dialed, 0.00u error at rel=1075):
  Stage 1: Fast long-jump / dive-rollout rel=1075 -> BC#1 (1569,254) -> bypass RC#8 -> BC#2 (985,1772) -> RC#8 (1277,1350) -> 100c star!
  Stage 2: ES bridge (~6-10f) from post-100c-dance onto US rel=1347..1423 (76f fv=85.2 slope-launch WF:S4 dive!) -> L6A1!
  Stage 3: Continuous Frame-0 JP WASM verify + 10/10 (rng, gt) invariance test!
"""
import ctypes
import math
import os
import random
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def steer(s, tx, tz, mag=127.0):
    dx, dz = tx - s.pos[0], tz - s.pos[2]
    if dx * dx + dz * dz < 1e-9:
        return 0, 0
    rel = math.atan2(dx, dz) - s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx, sy = math.sin(rel), -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx / m * mag)))), max(-128, min(127, int(round(sy / m * mag))))


def run_fast_leg(g, s, target_fn, stop_fn, max_f=120, dive_ok=True, avoid_rc8=False, avoid_pillar=False):
    """Fast SM64 flat-deck movement: run -> dive/rollout or long-jump -> steer straight to live target."""
    pads = []
    dive_cd = 0
    for k in range(max_f):
        if stop_fn(s):
            break
        tx, tz = target_fn(s)
        gx, gz = tx, tz
        if avoid_pillar and s.pos[2] < 80.0 and s.pos[0] < 2050.0:
            gx, gz = 2120.0, 220.0
        if avoid_rc8:
            # Stay cleanly on the deck east of RC#8 (1277, 1350) without going off the x>1550 cliff!
            if s.pos[2] < 1480.0 and s.pos[2] > 900.0:
                gx, gz = 1480.0, 1480.0
        sx, sy = steer(s, gx, gz, 127.0)
        d_goal = math.hypot(tx - s.pos[0], tz - s.pos[2])
        act = s.action
        btn = 0
        if dive_cd > 0:
            dive_cd -= 1
        if act == 0x00880456:  # ACT_DIVE_SLIDE -> instant rollout!
            btn = 0x8000
        elif act == 0x04000440 and dive_ok and dive_cd == 0 and d_goal > 240.0 and s.fvel > 28.0 and s.pos[2] > -150.0:
            dx, dz = gx - s.pos[0], gz - s.pos[2]
            des_yaw = int(round(math.atan2(dx, dz) * 65536.0 / (2.0 * math.pi)))
            if abs(jc.angle_diff_u16(s.yaw, des_yaw)) < 3500:
                btn = 0x4000  # B = DIVE!
                dive_cd = 12
        elif act == 0x04000440 and (k % 18 == 0) and d_goal > 150.0:
            btn = 0x8000
        p = GamePad(btn, sx, sy)
        g.step_game(p)
        pads.append(p)
    return pads


def live_bc(s, slot, fallback):
    best = None
    for o in jc.scan_jp_objects(s):
        if o["bhv"] == 0x7f5380 and o["pos"][1] > 2350.0:
            d = math.hypot(o["pos"][0] - fallback[0], o["pos"][2] - fallback[1])
            if best is None or d < best[0]:
                best = (d, o["pos"][0], o["pos"][2])
    return (best[1], best[2]) if best is not None else fallback


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_best_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_dur = 19994 - 18160  # 1834f (1835f incl)
    jp_entry = len(v13) + 304  # 18800

    # Prepare US rel=1347..1538 snapshots (k=0..30: 0=(1290,1384) idle, 15..28=approaching slope (1856,1000)!)
    u_post100 = 19803  # rel=1347: (1290.3, 2560.0, 1383.6) a=0xc400201
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_post100]: ug.step_game(p)
    us_snaps = {}
    for k in range(32):
        us_snaps[k] = (jc.dump_mutable(us_gen, ug), su.pos, su.vel, su.yaw, su.action)
        ug.step_game(us_pads[u_post100 + k])

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in seed1075: jg.step_game(p)
    sn1075 = jc.dump_mutable(jp_gen, jg)

    # Stage 1: Use proven fast BC#1 -> RC#8 -> BC#2 loop (c=100 at rel~1300!) + sweep jump phase & dive!
    best_post100 = None
    for j_mod in (14, 16, 18, 20, 22):
        for j_ph in (0, 6, 12):
            jc.restore_mutable(jp_gen, jg, sn1075)
            tail = []
            r_bc1 = r_rc8 = r_c100 = 0
            for k in range(280):
                if sj.coins >= 100 and sj.red_coins == 8:
                    r_c100 = 1075 + len(tail)
                    break
                if sj.coins < 93:
                    tx, tz = 1569.3, 254.0
                elif sj.red_coins < 8:
                    if r_bc1 == 0: r_bc1 = 1075 + len(tail)
                    tx, tz = 1277.0, 1350.0
                else:
                    if r_rc8 == 0: r_rc8 = 1075 + len(tail)
                    tx, tz = 985.0, 1771.5
                sx, sy = steer(sj, tx, tz, 127.0)
                btn = 0x8000 if ((k + j_ph) % j_mod == 0 and sj.action == 0x04000440) else 0
                p = GamePad(btn, sx, sy)
                jg.step_game(p); tail.append(p)
            if sj.coins < 100 or sj.red_coins < 8:
                continue

            # Wait out 100c cutscene + jump straight into 100c star (bhv == 0x7f5250)!
            grabbed = False
            for k in range(200):
                if sj.stars >= 16:
                    grabbed = True
                    break
                if sj.time_stop != 0:
                    p = GamePad(0, 0, 0)
                else:
                    st100 = [o["pos"] for o in jc.scan_jp_objects(sj) if o["bhv"] == 0x7f5250]
                    if st100:
                        sx, sy = steer(sj, st100[0][0], st100[0][2], 127.0)
                        d2 = math.hypot(st100[0][0] - sj.pos[0], st100[0][2] - sj.pos[2])
                        on_g = sj.action in (0x0c400201, 0x04000440, 0x04000470, 0x04000471, 0x04000472)
                        in_j = sj.action in (0x03000880, 0x03000881) and sj.vel[1] > 5.0
                        btn = 0x8000 if ((on_g and d2 < 200.0) or in_j) else 0
                        p = GamePad(btn, sx, sy)
                    else:
                        p = GamePad(0, 0, 0)
                jg.step_game(p); tail.append(p)
            if not grabbed:
                continue

            # Mash through 100c dance + dialog until control restored!
            done_dance = False
            for k in range(200):
                if sj.time_stop == 0 and sj.action == 0x0c400201 and k > 40:
                    done_dance = True
                    break
                btn = 0x8000 if (sj.time_stop != 0 and k % 2 == 0) else 0
                p = GamePad(btn, 0, 0)
                jg.step_game(p); tail.append(p)
            if not done_dance:
                continue
            r_post = 1075 + len(tail)
            d_us = math.hypot(sj.pos[0] - 1290.3, sj.pos[2] - 1383.6)
            eff = len(tail) + d_us / 35.0
            print(f"  Stage1 (jm={j_mod},jp={j_ph}): bc1={r_bc1} rc8={r_rc8} c100={r_c100} post100={r_post} d_us={d_us:.0f}u pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
            if best_post100 is None or eff < best_post100[0]:
                best_post100 = (eff, len(tail), list(tail), sj.pos, jc.dump_mutable(jp_gen, jg))

    if best_post100 is None:
        print("Stage 1 failed!", flush=True)
        return

    _, len1, tail1, p_post, sn_post = best_post100
    post16_pads = list(seed1075) + tail1
    post16_path = os.path.join(WORK, "seed_v014_fast_post16.m64")
    jc.save_m64(post16_path, hdr, post16_pads)
    print(f"\nSaved Stage 1 post100 seed: {post16_path} (f={len(post16_pads)}, rel={1075+len1}, pos={tuple(round(x,1) for x in p_post)})", flush=True)

    # Stage 2: 0.65m 1T --mode explore on atlas_v014_stageB.json from f=20354 -> stars:17@6.1!
    import shutil, subprocess
    atlas_bin = os.path.join(ROOT, "target/release/atlas_search")
    atlas_b = os.path.join(WORK, "atlas_v014_stageB.json")
    run_b = os.path.join(OUT_DIR, "work_v014_fast_stageB")
    shutil.rmtree(run_b, ignore_errors=True); os.makedirs(run_b, exist_ok=True)
    best_b = os.path.join(run_b, "best.m64")
    env_b = dict(os.environ)
    env_b.update({
        "RAYON_NUM_THREADS": "1", "OSS_SAVE_BUDGET_MB": "256", "OSS_MAX_SAVE_MB": "256",
        "OSS_ROM": jc.JP_ROM, "OSS_TRIAL_FROM": str(len(post16_pads)), "OSS_TRIAL_GOAL": "stars:17@6.1",
    })
    cmd_b = ["nice", "-n", "10", atlas_bin, atlas_b, "0.65", "1", "--mode", "explore",
             "--rom", jc.JP_ROM, "--seed", post16_path, "--out", run_b, "--export-m64", best_b]
    print(f"Stage 2: running 0.65m 1T explore from f={len(post16_pads)} -> stars:17@6.1...", flush=True)
    pb = subprocess.run(cmd_b, cwd=ROOT, env=env_b, capture_output=True, text=True, timeout=120)
    for ln in pb.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "best")):
            print(" ", ln.strip(), flush=True)
    assert os.path.exists(best_b), f"Stage 2 failed: {pb.stderr[-300:]}"

    def trim_17(pads):
        g_t = jp_gen.create_game(); s_t = jc.FastState(g_t, jc.JP)
        for i, p in enumerate(pads):
            g_t.step_game(p)
            if i >= 19875 and s_t.stars >= 17 and s_t.level == 6 and s_t.area == 1:
                return pads[:i + 1]
        return None

    _, b_pads = jc.load_m64(best_b)
    full_seed = trim_17(b_pads)
    assert full_seed is not None, "Stage 2 did not reach 17* L6A1!"
    seed_full_p = os.path.join(WORK, "seed_v014_fast_full.m64")
    jc.save_m64(seed_full_p, hdr, full_seed)
    print(f"Stage 2 DONE: {seed_full_p} len={len(full_seed)} dur={len(full_seed)-len(v13)}f ({len(full_seed)-len(v13)-1835:+d}f vs US!)", flush=True)

    # Stage 3: 2.2m 1T --mode speedup on atlas_v014_overlap_sp.json from OSS_SPEED_FROM=19875!
    atlas_sp = os.path.join(WORK, "atlas_v014_overlap_sp.json")
    run_sp = os.path.join(OUT_DIR, "work_v014_fast_sp")
    shutil.rmtree(run_sp, ignore_errors=True); os.makedirs(run_sp, exist_ok=True)
    best_sp = os.path.join(run_sp, "best.m64")
    env_sp = dict(os.environ)
    env_sp.update({
        "RAYON_NUM_THREADS": "1", "OSS_SAVE_BUDGET_MB": "256", "OSS_MAX_SAVE_MB": "256",
        "OSS_ROM": jc.JP_ROM, "OSS_SPEED_FROM": "19875", "OSS_TRIAL_GOAL": "stars:17@6.1",
        "OSS_SELECT": "route", "OSS_CORRIDOR": "0",
    })
    cmd_sp = ["nice", "-n", "10", atlas_bin, atlas_sp, "2.2", "42", "--mode", "speedup",
              "--rom", jc.JP_ROM, "--load-m64", seed_full_p, "--out", run_sp, "--export-m64", best_sp]
    print("Stage 3: running 2.2m 1T speedup from f=19875 -> stars:17@6.1...", flush=True)
    psp = subprocess.run(cmd_sp, cwd=ROOT, env=env_sp, capture_output=True, text=True, timeout=240)
    for ln in psp.stdout.splitlines():
        if any(k in ln.lower() for k in ("trial", "exported", "fastest", "saved")):
            print(" ", ln.strip(), flush=True)

    # Pick fastest between full_seed, fastest.m64, and best.m64!
    best_full = full_seed
    for cand_p in (os.path.join(run_sp, "fastest.m64"), best_sp):
        if os.path.exists(cand_p):
            _, cp = jc.load_m64(cand_p)
            tr = trim_17(cp)
            if tr is not None and len(tr) < len(best_full):
                best_full = tr

    # Continuous Frame-0 JP WASM verify + 10/10 (rng, gt) invariance test!
    out_p = os.path.join(OUT_DIR, "v014_wf_100c_s4_fast.m64")
    jc.save_m64(out_p, hdr, best_full)
    vhdr, vpads = jc.load_m64(out_p)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    assert vpads[:len(v13)] == list(v13)
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in vpads: g2.step_game(p)
    wf_mask = jc.read_u16(s2.base, jc.JP["gSaveBuffer"] + 0x0C + 1) & 0xFF
    assert crc == 0x4EAA3D0E and cc == 0x004A and s2.stars == 17 and s2.level == 6 and s2.area == 1 and wf_mask == 0x4F
    dur = len(vpads) - len(v13)

    # Check (rng, gt) coverage (10 trials)
    g3 = jp_gen.create_game(); s3 = jc.FastState(g3, jc.JP)
    for p in v13: g3.step_game(p)
    sn_v13 = jc.dump_mutable(jp_gen, g3)
    rng_pass = 0
    for trng, dgt in [(0x1234, 0), (0x5678, 1), (0x9abc, 2), (0xdef0, 3), (0x0001, 5),
                      (0xffff, 7), (0x4242, 11), (0x7777, 13), (0xaaaa, 17), (0x3333, 23)]:
        jc.restore_mutable(jp_gen, g3, sn_v13)
        ctypes.c_uint16.from_address(s3.base + jc.JP["gRandomSeed16"]).value = trng
        if dgt:
            cur_gt = jc.read_u32(s3.base, jc.JP["gGlobalTimer"])
            ctypes.c_uint32.from_address(s3.base + jc.JP["gGlobalTimer"]).value = cur_gt + dgt
        for p in vpads[len(v13):]: g3.step_game(p)
        wm = jc.read_u16(s3.base, jc.JP["gSaveBuffer"] + 0x0C + 1) & 0xFF
        if s3.stars == 17 and s3.level == 6 and s3.area == 1 and wm == 0x4F:
            rng_pass += 1

    print(f"\n[VERIFIED V014 FAST!!] {out_p} in {time.time()-t0:.1f}s", flush=True)
    print(f"  frames={len(vpads)} dur={dur}f (delta={dur-1835:+d}f vs US 1835f, saved {2083-dur:+d}f vs v014_opt 2083f, {2189-dur:+d}f vs chain!)", flush=True)
    print(f"  end: L{s2.level}A{s2.area} st={s2.stars} act=0x{s2.action:x} wf_mask=0x{wf_mask:02x} exit_rng=0x{s2.rng:04x} | RNG+GT={rng_pass}/10", flush=True)


if __name__ == "__main__":
    main()
