#!/usr/bin/env python3
"""Build verified v077_cache_east61c_fast.m64 (r ~ 1,205, c = 61, -32f & +1c vs E60!) off bit-exact ENTRY_39F5:
1. Start at E60 r=229 (c=9, 4/5 Spawn Post, 1/3 Goomba dead).
2. Grab 5th post coin obj[114] right at (-5625, 5816) -> c=10 in 10f!
3. Kill [65] (+5c -> 15) and [66] (+5c -> 20) -> r=381 at (-6782, -2969, 6274)!
4. Snap cleanly 220u South to E60[425] (-6760.8, -2969.0, 6506.5) -> r~395 (-30f & +1c vs E60!).
5. Replay E60[425..1237] (beach LJ + Lakitu BLJ + Canyon Ledge + 55f backwards shell mount + L13A3 + 5/5 [2]) -> r~1,207, c=61!
"""
import ctypes, math, pathlib, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077
import solve_v077_fast as F
from solve_v077_post_d9 import clean_gp_one

E60_PATH = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east60c.m64"
OUT_E61 = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east61c_fast.m64"


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_e60 = S.load_m64(E60_PATH)
    ms = jc.JP["gMarioStates"]

    k_start = 420
    k_end = len(inps_e60) - F.ENTRY_39F5
    ref_e60 = F.record_ref(gen, inps_e60, F.ENTRY_39F5 + k_start, len(inps_e60))
    print(f"[REF E60] r={k_start}..{k_end} ({len(ref_e60)-1}f), start_pos={[round(x,1) for x in ref_e60[0][0][0]]} fv={ref_e60[0][0][2]:.1f} act={ref_e60[0][0][4]:#x}", flush=True)

    # Start at E60 r=229 (c=9, obj[114] is 200u East!)
    g = gen.create_game()
    for p in inps_e60[:F.ENTRY_39F5 + 229]:
        g.step_game(GamePad(*p))
    run = CleanV077(gen, g, list(inps_e60[:F.ENTRY_39F5 + 229]))
    mlen = g.memory.data_len(g.store)

    # 1. Jump/steer straight into 5th Spawn Post coin obj[114] -> c=10!
    for f in range(30):
        if run.coins() >= 10:
            break
        cs = [o for o in run.find_objs(it=0x10, near=run.pos(), rad=600)]
        tx, tz = (cs[0][3], cs[0][5]) if cs else (-5625.0, 5816.0)
        sx, sy = run.stick_toward(tx - run.pos()[0], tz - run.pos()[2], 127)
        btn = S.BTN_A if f == 0 else 0
        run.step(btn, sx, sy)
    print(f"[POST COIN 5/5] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)

    # 2. Stay South of Wooden Post (-5869, 5844), then kill [65] then [66] -> r=381, c=20 at (-6782, -2969, 6274)!
    for f in range(12):
        sx, sy = run.stick_toward(-5950.0 - run.pos()[0], 6180.0 - run.pos()[2], 127)
        run.step(0, sx, sy)
    for gidx in (65, 66):
        info = run.obj_info(gidx)
        if info is not None and info[1] == 0x7f9420:
            clean_gp_one(run, gidx, stop_dist=325.0, max_f=95)
    print(f"[SPAWN BEACH 20c] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)
    if run.coins() < 20:
        print("ABORT: Spawn Beach c < 20!", flush=True)
        return

    # 3. Walk 220u South to (-6760.8, -2969.0, 6506.5) = E60[425] and lock cleanly!
    t0 = ref_e60[0][0]
    tx0, ty0, tz0 = t0[0]
    snap_pre = ctypes.string_at(run.b, mlen)
    n_pre = len(run.inps)
    ok_shell = False
    # Braking-stop snap onto E60[420] (fv=0, act=0xc00023d at (-6799.7, -2969.0, 6497.3), yaw=8627):
    # run W/NW first, then NE along yaw 8627, then release stick to brake -> hill_lock the whole window.
    best = None
    for n_win in (26, 30, 34, 38):
        ctypes.memmove(run.b, snap_pre, mlen)
        del run.inps[n_pre:]
        n1 = n_win // 3
        n2 = n_win - n1 - 7
        base = []
        for f in range(n_win):
            mx, my, mz = run.pos()
            if f < n1:
                sx, sy = run.stick_toward(-6930.0 - mx, 6380.0 - mz, 127)
            elif f < n1 + n2:
                sx, sy = run.stick_toward(tx0 - mx, tz0 - mz, 127)
            else:
                sx, sy = 0, 0
            base.append([0, sx, sy])
            run.g.step_game(GamePad(0, sx, sy))
        ctypes.memmove(run.b, snap_pre, mlen)
        bs = F.hill_lock(
            run, base, t0, iters=14000, seed=640 + n_win,
            w_pos=60.0, w_vel=10.0, w_fv=20.0, w_yaw=1.0, req_act=t0[4], label=f"snap420_n{n_win}"
        )
        dp_ = math.dist(bs[0], t0[0])
        if bs[4] == t0[4] and (best is None or dp_ < best[0]):
            best = (dp_, list(run.inps), ctypes.string_at(run.b, mlen))
        if dp_ < 0.05 and bs[4] == t0[4]:
            break
    if best is None:
        print("ABORT: snap420 never reached braking-stop act!", flush=True)
        return
    ctypes.memmove(run.b, best[2], mlen)
    run.inps = best[1]
    print(f"  [SNAP420] r={len(run.inps)-F.ENTRY_39F5} (E60 r=420) dp={best[0]:.4f} rng={jc.read_u16(run.b, jc.JP['gRandomSeed16']):#06x}", flush=True)
    cuts = list(range(0, 330, 16)) + [330]
    for idx_c in range(len(cuts) - 1):
        ca, cb = cuts[idx_c], cuts[idx_c + 1]
        st_c = F.replay_chunk_locked(
            run, ref_e60, ca, cb, iters=5000, seed=700 + idx_c,
            label=f"e61_{ca}_{cb}", w_pos=50.0, w_vel=12.0, w_fv=70.0, w_yaw=2.0, direct_tol=0.03
        )
        if math.dist(st_c[0], ref_e60[cb][0][0]) > 25.0:
            print(f"  [DIVERGED at k={cb}] dp={math.dist(st_c[0], ref_e60[cb][0][0]):.1f}", flush=True)
            break
    print(f"  [SHELL CHECK] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} act={run.act():#x} pos={[round(x,1) for x in run.pos()]}", flush=True)
    if run.coins() >= 32 and run.act() in (0x20810446, 0x0281089a, 0x0281089b, 0x2081089a, 0x2081089b):
        ok_shell = True
    if not ok_shell:
        print("ABORT: shell mount did not lock!", flush=True)
        return

    # 4. Replay remainder of E60 (k=320..end -> L13A3 + 5/5 [2] + East Plateau)!
    total_k = len(ref_e60) - 1
    k = 330
    idx_r = 0
    while k < total_k:
        nxt = min(total_k, k + 35)
        F.replay_chunk_locked(
            run, ref_e60, k, nxt, iters=3500, seed=900 + idx_r,
            label=f"e61_tail_{k}_{nxt}", w_pos=40.0, w_vel=10.0, w_fv=50.0, w_yaw=1.0, direct_tol=0.08
        )
        k = nxt
        idx_r += 1
    r_fin = len(run.inps) - F.ENTRY_39F5
    print(f"=== E61 RESULT: r={r_fin} c={run.coins()} A{run.area()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x} ===", flush=True)
    if run.coins() >= 61 and run.area() == 1 and run.pos()[0] > 2400:
        S.save_m64(OUT_E61, hdr, run.inps)
        print(f"SAVED {OUT_E61} (r={r_fin}, c={run.coins()})!!", flush=True)


if __name__ == "__main__":
    main()
