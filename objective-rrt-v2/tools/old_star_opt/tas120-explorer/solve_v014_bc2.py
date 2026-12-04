#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> ~+40..+100f, saving ~255..315f!!):
In our +4f-cost 0x818b seed (_tmp_v014_818b_opt.m64):
  - At f=19,915 (rel=1415), Mario is on y=2560 at [1578, 2560, 1121] with 93c, 7/8 reds!
  - Red Coin #8 is at (1277, 2600, 1350) (+2c -> 95c, 8/8 reds)!
  - Blue Coin #2 (0x7f5380, +5c -> 100c!) is sitting STILL on y=2560 at (926, 2560, 1934)!
  - Order trick: grab Blue Coin #2 FIRST (or RC#8 -> stay on y=2560 -> Blue Coin #2!) so Mario
    hits 100c right on y=2560, grabs the 100c star immediately, and drops straight to S4 [4553, 320, 2457]!
"""
import copy, json, math, os, shutil, struct, subprocess, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_BIN = os.path.join(BASE, "target/release/atlas_search")
STAR120_JP = os.path.join(BASE, "oss2/atlases/star120_jp.json")
OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 18496
US_START = 18161
US_END = 19996
US_VISIT_LEN = 1835
OLD_DELTA = 354


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def walk_to(g, sj, pads, tx, tz, tol=50.0, max_f=100, jump_every=0, stop_fn=None):
    for k in range(max_f):
        if stop_fn and stop_fn(sj):
            return True
        if sj.time_stop != 0:
            p = GamePad(0, 0, 0)
            g.step_game(p); pads.append(p)
            continue
        dx, dz = tx - sj.pos[0], tz - sj.pos[2]
        d = math.hypot(dx, dz)
        if d <= tol:
            return True
        sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz, mag=127.0 if d > 80 else 80.0)
        btn = 0x8000 if (jump_every and k % jump_every == 0 and abs(sj.vel[1]) < 1.0) else 0
        p = GamePad(btn, sx, sy)
        g.step_game(p); pads.append(p)
    return False


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, pads_818b = jc.load_m64(os.path.join(OUT_ROOT, "_tmp_v014_818b_opt.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    # Replay 0x818b to f=19,915 (rel=1415, [1578, 2560, 1121], 93c, 7rc)!
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for f in range(19915): g.step_game(pads_818b[f])
    snap_19915 = jc.dump_mutable(jp_gen, g)
    print(f"At 19915: c={sj.coins} rc={sj.red_coins} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}", flush=True)

    # Try BOTH orders from f=19915 (staying on y=2560!):
    # Order A: RC#8 (1277, 1350) -> Blue Coin #2 (926, 1934) -> 100c star -> S4!
    # Order B: Blue Coin #2 (926, 1934) -> RC#8 (1277, 1350) -> 100c star -> S4!
    best_16star = None
    for f_start in (19910, 19913, 19915, 19917, 19919):
        for order in ("RC_then_BC", "BC_then_RC"):
            for je in (0, 14, 22):
                jc.restore_mutable(jp_gen, g, snap_19915); sj.refresh_base()
                if f_start < 19915:
                    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
                    for f in range(f_start): g.step_game(pads_818b[f])
                else:
                    for f in range(19915, f_start): g.step_game(pads_818b[f])
                pads = list(pads_818b[:f_start])
                if order == "RC_then_BC":
                    walk_to(g, sj, pads, 1277, 1350, tol=55, max_f=55, jump_every=je, stop_fn=lambda s: s.red_coins == 8)
                    # wait out cutscene if active
                    for _ in range(110):
                        if sj.time_stop == 0: break
                        p = GamePad(0, 0, 0); g.step_game(p); pads.append(p)
                    walk_to(g, sj, pads, 926, 1934, tol=45, max_f=70, jump_every=je, stop_fn=lambda s: s.coins >= 100)
                else:
                    walk_to(g, sj, pads, 926, 1934, tol=45, max_f=75, jump_every=je, stop_fn=lambda s: s.coins >= 98)
                    walk_to(g, sj, pads, 1277, 1350, tol=55, max_f=75, jump_every=je, stop_fn=lambda s: s.coins >= 100 and s.red_coins == 8)
                if sj.coins >= 100 and sj.red_coins == 8 and sj.pos[1] > 2200:
                    # Wait for cutscene + grab 100c star (spawns right above Mario!)
                    for k in range(150):
                        if sj.stars >= 16 and sj.time_stop == 0 and not sj.busy():
                            break
                        if sj.stars == 15 and sj.time_stop == 0:
                            # Jump slightly to grab 100c star right above Mario!
                            p = GamePad(0x8000 if k % 15 == 0 else 0, 0, 0)
                        else:
                            p = GamePad(0, 0, 0)
                        g.step_game(p); pads.append(p)
                    if sj.stars == 16:
                        print(f"  >>> HIT 16* (100c+8rc) AT f={len(pads)}!! f_start={f_start} order={order} je={je} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}", flush=True)
                        if best_16star is None or len(pads) < best_16star[0]:
                            best_16star = (len(pads), pads, f_start, order, je)
    if best_16star is None:
        print("Did not hit 16* on y=2560 directly; debug!", flush=True)
        return

    f16, pads16, fs, ord_, je_ = best_16star
    print(f"BEST 16* (100c + S4 SPAWNED!) AT f={f16} (vs chain/v014 16* done at 20370 -> -{20370-f16}f!!) — running 1m 1T Drop-2 atlas_search to S4 -> L6A1!", flush=True)

    # Now finish S4 Red Coin Star [4553, 320, 2457] -> L6A1 via 1.0m 1T nice -n 10 Drop-2 atlas_search (locked min_stars=16!)
    work_dir = os.path.join(OUT_ROOT, "v014_bc2_s4")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    jc.save_m64(seed_m64, hdr_jp, pads16)

    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_WF":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 16
            c["params"]["max_stars"] = 17
            c["params"]["stage_bonus"] = 100
            c["children"] = [sub for sub in c.get("children", []) if sub["name"] in ("WFStar",)]
            c["params"]["directive_rules"] = [
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 95.0,
                        "Mission::ReachRedCoinStar": 95.0,
                        "Mission::ReachStar": 0.0,
                    },
                }
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Mission::ReachStar"] = 0.0
    dw["Mission::ReachRedCoinStar"] = 95.0
    dw["Star::Collect"] = 95.0
    atlas_path = os.path.join(work_dir, "v014_bc2_s4_atlas.json")
    with open(atlas_path, "w") as f:
        json.dump(d, f, indent=2)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(len(pads16))
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, "1.00", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    subprocess.run(cmd, cwd=BASE, env=env, text=True)

    if not os.path.exists(best_m64):
        print("NO best.m64!", flush=True)
        return
    _, bp = jc.load_m64(best_m64)
    g_t = jp_gen.create_game(); st = jc.FastState(g_t, jc.JP)
    out = []
    cut = None
    for f, p in enumerate(bp):
        g_t.step_game(p); out.append(p)
        if f >= PRE_LEN + 500 and st.stars == 17 and st.course_stars[1] == 0x4F and st.level == 6 and st.area == 1 and not st.in_save_menu():
            cut = f + 1; break
    if cut is None and st.stars == 17 and st.course_stars[1] == 0x4F:
        for _ in range(180):
            if st.level == 6 and st.area == 1 and not st.in_save_menu():
                cut = len(out); break
            p = jc.save_menu_mash_pad(st, out[-1].button)
            g_t.step_game(p); out.append(p)
    if cut is None:
        print(f"MISS: end L{st.level}A{st.area} st={st.stars} cs_wf={hex(st.course_stars[1])} f={len(bp)}", flush=True)
        return
    trimmed = out[:cut]
    tmp = os.path.join(OUT_ROOT, "_tmp_v014_bc2_final.m64")
    jc.save_m64(tmp, hdr_jp, trimmed)
    h2, p2 = jc.load_m64(tmp)
    crc, cty = struct.unpack_from("<IH", h2, 0xE4)
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    max_c = 0
    for f, p in enumerate(p2):
        gv.step_game(p)
        if f >= PRE_LEN and sv.level == 24 and sv.coins > max_c: max_c = sv.coins
    pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre13)], pre13))
    vf = len(p2) - PRE_LEN; vd = vf - US_VISIT_LEN
    ok = pref_ok and crc == 0x4EAA3D0E and cty == 0x004A and sv.stars == 17 and sv.course_stars[1] == 0x4F and sv.level == 6 and sv.area == 1 and not sv.in_save_menu()
    print(f"FINAL V014 VERIFY: ok={ok} pref_ok={pref_ok} crc={hex(crc)} cty={hex(cty)} total={len(p2)}f vf={vf}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f L{sv.level}A{sv.area} st={sv.stars} cs_wf={hex(sv.course_stars[1])} max_c={max_c} pos={[round(x,1) for x in sv.pos]} act={hex(sv.action)} rng=0x{sv.rng:04x}", flush=True)
    if ok:
        keep = True
        if os.path.exists(opt_path):
            _, oldp = jc.load_m64(opt_path)
            if len(oldp) <= len(p2): keep = False
        if keep:
            shutil.copy2(tmp, opt_path)
            print(f">>> NEW BEST {opt_path}: {len(p2)}f (vd={vd:+d}f, SAVED={OLD_DELTA-vd:+d}f) <<<", flush=True)


if __name__ == "__main__":
    main()
