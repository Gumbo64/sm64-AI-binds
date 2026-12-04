#!/usr/bin/env python3
"""Solve V057 Hop 9: Airborne 57c -> Pyramid Top Clip -> L8A2 [0, 5500, 256]
-> Verbatim 1,179f 7310M L8A2 Lockstep -> L6A3 + Strict Frame-0 JP WASM verification!

Supports both East-face and North-face/South-face approaches (4-sided symmetric bhvPyramidTop
centered at (-2048, 1536, -1024), base y=1280, square [-2559..-1536] x [-1535..-512]).
"""
import argparse, json, math, os, random, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
import jp_core as jc
import solve_v057_fast as v57mod
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state
from solve_v057_fly_hops import yaw_err, decode_knots
from solve_v057_fly_hops_v2 import shoot_hop_v2

PYR_CX, PYR_CY, PYR_CZ = -2048.0, 1280.0, -1024.0


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def try_clip_from_approach(jp_gen, g_jp, sj, snap_near, max_f=110):
    """From a state near the Pyramid Top edge (d_xz < 750 from center, y in [1250..1600]),
    try fast flying/dive/standing seam clips into L8A2 [0, 5500, 256] without touching S2 star.
    """
    best = None

    def run_seq(fn_pad, limit=max_f):
        jc.restore_mutable(jp_gen, g_jp, snap_near); sj.refresh_base()
        pads = []
        for k in range(limit):
            p = fn_pad(k, sj)
            g_jp.step_game(p)
            pads.append(p)
            if sj.stars > 61:
                return None  # accidentally touched S2 star!
            if sj.level == 8 and sj.area == 2:
                pos = sj.pos
                if abs(pos[0]) < 50.0 and pos[1] > 5000.0 and abs(pos[2] - 256.0) < 50.0:
                    return pads
                return None
        return None

    # Strategy 1: Direct aerial dive / Z-cancel / fly-into-seam + A-jump on y=1280 ledge
    for drop_k in range(0, 14):
        for drop_btn in (0x0000, 0x2000, 0x4000):  # none, Z (ground pound/cancel), B (dive)
            for a_delay in (0, 1, 2, 3, 4, 6):
                def make_fn(dk=drop_k, db=drop_btn, ad=a_delay):
                    landed_k = [-1]
                    def fn(k, s):
                        mx, my, mz = s.pos
                        dx, dz = PYR_CX - mx, PYR_CZ - mz
                        if s.action == 0x10880899:
                            if k == dk and db != 0:
                                return GamePad(db, 0, 0)
                            # Steer toward center and dive gently into seam
                            des = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                            err = yaw_err(des, read_fly_state(s)[5])
                            sx = int(clamp(-err * 0.04, -127, 127))
                            sy = 127 if my > 1340.0 else (-127 if my < 1270.0 else 40)
                            return GamePad(0, sx, sy)
                        if my <= 1285.0 and landed_k[0] < 0:
                            landed_k[0] = k
                        sx, sy = world_to_stick(s.lakitu_yaw, dx, dz, mag=127.0)
                        btn = 0
                        if landed_k[0] >= 0 and (k - landed_k[0]) in (ad, ad + 1, ad + 12):
                            btn = 0x8000
                        elif s.action == 0x00880456:  # ACT_DIVE_SLIDE
                            btn = 0x8000 if (k % 3 == 0) else 0
                        return GamePad(btn, sx, sy)
                    return fn
                res = run_seq(make_fn(), limit=min(max_f, best[0] - 1) if best else max_f)
                if res is not None:
                    best = (len(res), res, f"direct dk={drop_k} db=0x{drop_btn:x} ad={a_delay}")
                    print(f"  [TopClip] FOUND {best[2]} in {best[0]}f!", flush=True)
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=os.path.join(BASE, "runs/old_star_opt/scout-5/v057_ckpt_57c.json"))
    ap.add_argument("--out", default=os.path.join(BASE, "runs/old_star_opt/scout-5/v057_fly_backup.m64"))
    ap.add_argument("--face", default="east", choices=["east", "north", "south", "west"])
    args = ap.parse_args()

    t0 = time.time()
    ck = json.load(open(args.ckpt))
    assert ck["coins"] >= 57, f"Checkpoint only has {ck['coins']} coins (stage={ck['stage']})!"
    print(f"Loaded {args.ckpt}: stage={ck['stage']} n_pads={ck['n_pads']} coins={ck['coins']} end={[round(v,1) for v in ck['end_state'][:3]]}", flush=True)

    route = json.load(open(jc.ROUTE_JSON))
    visit57 = route["visits"][57]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr_jp, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    rel_start = ck.get("rel_start", 1175)
    if ck.get("mode") == "npre9_0xf82c":
        from solve_v057_tight30 import build_npre9_prefix
        g_jp, sj, base_pads, df_l6 = build_npre9_prefix(us_gen, jp_gen, us_pads, jp_v56, rel_start=rel_start)
        print(f"Built npre9_0xf82c prefix: len={len(base_pads)}f (df_l6={df_l6:+d}f)", flush=True)
    else:
        g_us = us_gen.create_game()
        for f in range(71022): g_us.step_game(us_pads[f])
        g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
        for p in jp_v56: g_jp.step_game(p)
        sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)
        while sess.u_idx < 71022 + rel_start:
            sess.step_once()
        base_pads = list(sess.jp_pads)
    for p in ck["pads"]:
        if isinstance(p, (list, tuple)) and len(p) == 2:
            gp = GamePad(0, int(p[0]), int(p[1]))
        else:
            gp = GamePad(int(p[0]), int(p[1]), int(p[2]))
        g_jp.step_game(gp)
        base_pads.append(gp)
    snap_57c = jc.dump_mutable(jp_gen, g_jp)
    sj.refresh_base()
    st0 = read_fly_state(sj)
    print(f"Replayed to 57c (total_f={len(base_pads)}, rel={len(base_pads)-104205}): c={sj.coins} pos={[round(v,1) for v in st0[:3]]} fa1={st0[5]} av1={st0[7]}", flush=True)

    # Target point just outside the chosen symmetric face of bhvPyramidTop at y=1355
    face_targets = {
        "east":  (-1480.0, 1365.0, -1024.0),
        "north": (-2048.0, 1365.0, -1590.0),
        "south": (-1976.0, 1365.0,  -475.0),
        "west":  (-2615.0, 1365.0, -1024.0),
    }
    tx, ty, tz = face_targets[args.face]
    dist_est = math.hypot(tx - st0[0], tz - st0[2])
    t_est = max(6, int(round(dist_est / 345.0)))
    T_range = sorted(set(max(5, t_est + dt) for dt in (-3, -2, -1, 0, 1, 2, 3, 4, 6)))
    print(f"Hop 9a -> {args.face} face ({tx:.0f},{ty:.0f},{tz:.0f}), dist={dist_est:.0f}u, T_range={T_range}", flush=True)

    def chk_top(g, s, pads):
        st = read_fly_state(s)
        d_xz = math.hypot(st[0] - tx, st[2] - tz)
        dy = abs(st[1] - ty)
        # Also allow direct entry into L8A2 during the flight hop itself!
        if s.level == 8 and s.area == 2:
            return True, 10000.0, "DIRECT_L8A2"
        ok = (s.stars == 61 and s.coins >= 57 and d_xz < 260.0 and 1260.0 <= st[1] <= 1560.0)
        return ok, -(d_xz + 2.0 * dy), f"d_xz={d_xz:.0f} y={st[1]:.0f} fa1={st[5]} fa0={st[4]}"

    h9a = shoot_hop_v2(jp_gen, g_jp, sj, snap_57c,
                       waypoints=[(tx, ty, tz, 140.0)],
                       T_range=T_range,
                       next_target=(PYR_CX, PYR_CY, PYR_CZ),
                       min_y=90.0, end_y_range=(1295.0, 1470.0),
                       wasm_check_fn=chk_top, K=7, gens=75, pop_n=190, seed=91,
                       tag=f"Hop9a_PyrTop_{args.face}", turn_dir=0)
    if not h9a:
        print("Hop 9a failed!", flush=True)
        sys.exit(1)

    l8a1_pads = list(base_pads) + [GamePad(0, sx, sy) for sx, sy in h9a[4]]
    snap_near = h9a[5]
    jc.restore_mutable(jp_gen, g_jp, snap_near); sj.refresh_base()
    if not (sj.level == 8 and sj.area == 2):
        clip = try_clip_from_approach(jp_gen, g_jp, sj, snap_near, max_f=110)
        if clip is None:
            print("Hop 9b TopClip failed from approach!", flush=True)
            sys.exit(1)
        l8a1_pads.extend(clip[1])

    ok, info = v57mod.splice_l8a2_and_verify(hdr_jp, l8a1_pads, us_gen, jp_gen, us_pads, visit57, args.out)
    # Also assert exact 104,205 prefix match vs chain/v056.m64!
    if ok:
        _, out_pads = jc.load_m64(args.out)
        pref_ok = (len(out_pads) > len(jp_v56) and all(
            (out_pads[i].button, out_pads[i].stick_x, out_pads[i].stick_y) ==
            (jp_v56[i].button, jp_v56[i].stick_x, jp_v56[i].stick_y)
            for i in range(len(jp_v56))
        ))
        info["prefix_v056_exact"] = pref_ok
    print(f"\n[FINAL V057 VERIFY] ok={ok} ({time.time()-t0:.1f}s) -> {args.out}\n{json.dumps(info, indent=2)}", flush=True)
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
