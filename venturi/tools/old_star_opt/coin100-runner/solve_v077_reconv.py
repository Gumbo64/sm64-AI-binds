#!/usr/bin/env python3
"""Solve V077 THI:100c+S3 exact JP reconvergence from 077_THI_s100c.bin.

Indexing convention (verified):
  us_tr[r] is the state AFTER applying us_inps[r].
  So applying us_inps[a+1 : b+1] transitions us_tr[a] -> us_tr[b].
  In JP, after us_inps[0..1251] (len=1252), Mario exits Koopa DIALOG 9 at
  act=0x0c400201, matching US u1246 (+5f).
"""
import ctypes, json, math, pathlib, random, struct, sys
ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

WASM_JP = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
REP_JSON = ROOT / "tools/jp_port/repairs/077_THI_s100c.json"
REP_BIN = ROOT / "tools/jp_port/repairs/077_THI_s100c.bin"
CKPT_JSON = ROOT / "tools/old_star_opt/coin100-runner/v077_reconv_ckpt.json"

d = json.load(open(REP_JSON))
F = {name: i for i, name in enumerate(d["us_traj_fields"])}
us_tr = d["us_trajectory"]
us_inps = d["us_inputs"]

def mstate(g):
    b = jc._base_ptr(g); m = jc.JP["gMarioStates"]
    x = jc.read_f32(b, m + 0x3c); y = jc.read_f32(b, m + 0x40); z = jc.read_f32(b, m + 0x44)
    vx = jc.read_f32(b, m + 0x48); vy = jc.read_f32(b, m + 0x4c); vz = jc.read_f32(b, m + 0x50)
    fv = jc.read_f32(b, m + 0x54)
    yaw = jc.read_i16(b, m + 0x2e)
    act = jc.read_u32(b, m + 0x0c)
    c = jc.read_i16(b, m + jc.MARIO_numCoins)
    st = jc.read_i16(b, m + jc.MARIO_numStars)
    lv = jc.read_i16(b, jc.JP["gCurrLevelNum"])
    return (x, y, z, vx, vy, vz, fv, yaw, act, c, st, lv)

def us_ref(r):
    t = us_tr[r]
    return (t[F['x']], t[F['y']], t[F['z']], t[F['vx']], t[F['vy']], t[F['vz']],
            math.hypot(t[F['vx']], t[F['vz']]), t[F['yaw']], t[F['action']], t[F['coins']], t[F['stars']], t[F['level']])

def ang_diff(a, b):
    d0 = (a - b) & 0xFFFF
    return d0 - 65536 if d0 >= 32768 else d0

def pos_dist(s, ref):
    return math.sqrt((s[0]-ref[0])**2 + (s[1]-ref[1])**2 + (s[2]-ref[2])**2)

def vel_dist(s, ref):
    return math.sqrt((s[3]-ref[3])**2 + (s[4]-ref[4])**2 + (s[5]-ref[5])**2)

def lock_segment(gen, g, state_start, base_seq, target_r, *,
                 iters=800, seed=42, w_pos=1.0, w_vel=1.5, w_yaw=0.002,
                 req_act=None, check_fn=None, label="seg"):
    rng = random.Random(seed)
    ref = us_ref(target_r)
    n = len(base_seq)
    def eval_seq(seq):
        jc.restore_mutable(gen, g, state_start)
        for idx, p in enumerate(seq):
            g.step_game(GamePad(p[0], p[1], p[2]))
            if check_fn is not None:
                pen = check_fn(idx, mstate(g))
                if pen > 1e8:
                    return pen, mstate(g)
        s = mstate(g)
        dp = pos_dist(s, ref)
        dv = vel_dist(s, ref)
        dy = abs(ang_diff(s[7], ref[7]))
        pen = w_pos * dp + w_vel * dv + w_yaw * dy
        if req_act is not None and s[8] != req_act:
            pen += 5000.0
        elif req_act is None and s[8] != ref[8]:
            pen += 2000.0
        if check_fn is not None:
            pen += check_fn(n, s)
        return pen, s

    best_seq = [list(p) for p in base_seq]
    best_cost, best_s = eval_seq(best_seq)
    print(f"[{label}] init -> cost={best_cost:.3f} dp={pos_dist(best_s, ref):.3f} dv={vel_dist(best_s, ref):.3f} dy={abs(ang_diff(best_s[7], ref[7]))} act={best_s[8]:#x} (ref {ref[8]:#x})", flush=True)

    for it in range(iters):
        if best_cost < 0.015 and best_s[8] == (req_act if req_act is not None else ref[8]):
            break
        cand = [list(p) for p in best_seq]
        if it < iters * 0.4:
            scale = 35
            k_mut = rng.choice([1, 1, 2, 3, max(1, n // 4)])
        elif it < iters * 0.75:
            scale = 10
            k_mut = rng.choice([1, 1, 2])
        else:
            scale = 2
            k_mut = 1
        for _ in range(k_mut):
            idx = rng.randrange(n)
            if rng.random() < 0.12 and it < iters * 0.5:
                cand[idx][1] = rng.randint(-128, 127)
                cand[idx][2] = rng.randint(-128, 127)
            else:
                cand[idx][1] = max(-128, min(127, cand[idx][1] + rng.randint(-scale, scale)))
                cand[idx][2] = max(-128, min(127, cand[idx][2] + rng.randint(-scale, scale)))
        cost, s = eval_seq(cand)
        if cost < best_cost:
            best_cost, best_seq, best_s = cost, cand, s
            if it % 50 == 0 or best_cost < 0.5:
                print(f"[{label}] it={it} cost={best_cost:.4f} dp={pos_dist(s, ref):.4f} dv={vel_dist(s, ref):.4f} dy={abs(ang_diff(s[7], ref[7]))} act={s[8]:#x}", flush=True)
    print(f"[{label}] DONE -> cost={best_cost:.4f} dp={pos_dist(best_s, ref):.4f} dv={vel_dist(best_s, ref):.4f} dy={abs(ang_diff(best_s[7], ref[7]))} act={best_s[8]:#x}", flush=True)
    return best_seq, best_s

def main():
    gen = SM64GameGenerator(open(WASM_JP, "rb").read())
    g = gen.create_game()
    raw_bin = open(REP_BIN, "rb").read()
    ctypes.memmove(jc._base_ptr(g), raw_bin, len(raw_bin))
    SEED_RNG = 0x8644
    ctypes.memmove(jc._base_ptr(g) + jc.JP["gRandomSeed16"], struct.pack("<H", SEED_RNG), 2)
    s0 = jc.dump_mutable(gen, g)

    # 1. Replay us_inps[:1252] -> Mario exits Koopa DIALOG 9 at act=0xc400201 (matching u1246, +5f)
    jc.restore_mutable(gen, g, s0)
    for p in us_inps[:1252]:
        g.step_game(GamePad(*p))
    s_u1246 = jc.dump_mutable(gen, g)
    st1246 = mstate(g)
    print(f"After Koopa DIALOG 9 (len=1252 -> u1246): pos=({st1246[0]:.1f},{st1246[1]:.1f},{st1246[2]:.1f}) act={st1246[8]:#x} c={st1246[9]}", flush=True)

    ckpt = json.load(open(CKPT_JSON)) if CKPT_JSON.exists() else {}

    # 2. Lock u1246 -> u1275 (29 frames: us_inps[1247:1276])
    if "seg_1246_1275" not in ckpt:
        base = [list(p) for p in us_inps[1247:1276]]
        seg, _ = lock_segment(gen, g, s_u1246, base, 1275, iters=1200, seed=101, label="u1246->u1275")
        ckpt["seg_1246_1275"] = seg
        json.dump(ckpt, open(CKPT_JSON, "w"))
    else:
        seg = ckpt["seg_1246_1275"]

    jc.restore_mutable(gen, g, s_u1246)
    for p in seg: g.step_game(GamePad(*p))
    # Replay verbatim u1275 -> u1370: us_inps[1276:1371]
    for p in us_inps[1276:1371]: g.step_game(GamePad(*p))
    s_u1370 = jc.dump_mutable(gen, g)
    st1370 = mstate(g)
    ref1370 = us_ref(1370)
    print(f"At u1370: dp={pos_dist(st1370, ref1370):.4f} dv={vel_dist(st1370, ref1370):.4f} dy={abs(ang_diff(st1370[7], ref1370[7]))} c={st1370[9]} (ref {ref1370[9]}) pos=({st1370[0]:.2f},{st1370[1]:.2f},{st1370[2]:.2f})", flush=True)

    # 3. THI Ceiling BLJ hop-by-hop: u1370 -> u1400 (us_inps[1371:1401])
    if "seg_blj_1370_1400" not in ckpt:
        milestones = [r for r in range(1371, 1401) if us_ref(r)[8] == 0x00000479 or r == 1400]
        print("BLJ milestones:", milestones, flush=True)
        blj_seq = []
        states_at = [(1370, s_u1370, 0)] # (r, state, seq_len)
        idx_m = 0
        while idx_m < len(milestones):
            mr = milestones[idx_m]
            cur_r, cur_state, seq_len = states_at[-1]
            sub_base = [list(p) for p in us_inps[cur_r + 1 : mr + 1]]
            def blj_chk(idx, s):
                if s[1] < -515.0:
                    return 1e9
                return 0.0
            sub_opt, st_m = lock_segment(
                gen, g, cur_state, sub_base, mr,
                iters=600, seed=200 + mr, w_pos=3.0, w_vel=1.0, w_yaw=0.005,
                req_act=us_ref(mr)[8], check_fn=blj_chk, label=f"blj_{cur_r}->{mr}"
            )
            if st_m[8] != us_ref(mr)[8] and len(states_at) >= 2:
                # Backtrack 1 milestone and jointly solve prev_r -> mr!
                states_at.pop()
                prev_r, prev_state, prev_len = states_at[-1]
                prev_sub = blj_seq[prev_len:]
                blj_seq = blj_seq[:prev_len]
                joint_base = prev_sub + [list(p) for p in us_inps[cur_r + 1 : mr + 1]]
                sub_opt, st_m = lock_segment(
                    gen, g, prev_state, joint_base, mr,
                    iters=1200, seed=500 + mr, w_pos=3.0, w_vel=1.0, w_yaw=0.005,
                    req_act=us_ref(mr)[8], check_fn=blj_chk, label=f"blj_joint_{prev_r}->{mr}"
                )
                blj_seq.extend(sub_opt)
                jc.restore_mutable(gen, g, prev_state)
                for p in sub_opt: g.step_game(GamePad(*p))
            else:
                blj_seq.extend(sub_opt)
                jc.restore_mutable(gen, g, cur_state)
                for p in sub_opt: g.step_game(GamePad(*p))
            states_at.append((mr, jc.dump_mutable(gen, g), len(blj_seq)))
            idx_m += 1
        ckpt["seg_blj_1370_1400"] = blj_seq
        json.dump(ckpt, open(CKPT_JSON, "w"))
    else:
        blj_seq = ckpt["seg_blj_1370_1400"]

    jc.restore_mutable(gen, g, s_u1370)
    for p in blj_seq: g.step_game(GamePad(*p))
    s_u1400 = jc.dump_mutable(gen, g)
    st1400 = mstate(g)
    ref1400 = us_ref(1400)
    print(f"At u1400 (BLJ!): dp={pos_dist(st1400, ref1400):.4f} fv={st1400[6]:.2f} (ref {-ref1400[6]:.2f}) yaw={st1400[7]} (ref {ref1400[7]}) act={st1400[8]:#x}", flush=True)

    # 4. u1400 -> u1425 (us_inps[1401:1426])
    if "seg_1400_1425" not in ckpt:
        base = [list(p) for p in us_inps[1401:1426]]
        seg_1400, _ = lock_segment(gen, g, s_u1400, base, 1425, iters=1200, seed=301, label="u1400->u1425")
        ckpt["seg_1400_1425"] = seg_1400
        json.dump(ckpt, open(CKPT_JSON, "w"))
    else:
        seg_1400 = ckpt["seg_1400_1425"]

    jc.restore_mutable(gen, g, s_u1400)
    for p in seg_1400: g.step_game(GamePad(*p))
    s_u1425 = jc.dump_mutable(gen, g)
    st1425 = mstate(g)
    print(f"At u1425: dp={pos_dist(st1425, us_ref(1425)):.4f} c={st1425[9]} (ref {us_ref(1425)[9]})", flush=True)

    # 5. u1425 -> u1465 (us_inps[1426:1466])
    for p in us_inps[1426:1466]: g.step_game(GamePad(*p))
    st1465 = mstate(g)
    print(f"Verbatim u1425->u1465: dp={pos_dist(st1465, us_ref(1465)):.4f} dv={vel_dist(st1465, us_ref(1465)):.4f} c={st1465[9]} (ref {us_ref(1465)[9]})", flush=True)
    if "seg_1425_1465" not in ckpt:
        if pos_dist(st1465, us_ref(1465)) > 0.2 or st1465[9] != us_ref(1465)[9]:
            base = [list(p) for p in us_inps[1426:1466]]
            seg_1425, _ = lock_segment(gen, g, s_u1425, base, 1465, iters=1200, seed=302, label="u1425->u1465")
        else:
            seg_1425 = [list(p) for p in us_inps[1426:1466]]
        ckpt["seg_1425_1465"] = seg_1425
        json.dump(ckpt, open(CKPT_JSON, "w"))
    else:
        seg_1425 = ckpt["seg_1425_1465"]

    jc.restore_mutable(gen, g, s_u1425)
    for p in seg_1425: g.step_game(GamePad(*p))
    s_u1465 = jc.dump_mutable(gen, g)
    st1465 = mstate(g)
    print(f"At u1465: dp={pos_dist(st1465, us_ref(1465)):.4f} c={st1465[9]} (ref {us_ref(1465)[9]})", flush=True)

    # 6. u1465 -> u1515 (us_inps[1466:1516], INCLUDING u1510->u1511 corner clip onto y=-1535.0!)
    if "seg_1465_1515" not in ckpt:
        # First probe verbatim u1465 -> u1515!
        for r in range(1466, 1516):
            g.step_game(GamePad(*us_inps[r]))
            if r >= 1505:
                st = mstate(g); ref = us_ref(r)
                print(f"  verbatim u{r}: pos=({st[0]:.1f},{st[1]:.1f},{st[2]:.1f}) act={st[8]:#x} dp={pos_dist(st, ref):.2f} (ref ({ref[0]:.1f},{ref[1]:.1f},{ref[2]:.1f}) {ref[8]:#x})", flush=True)
        if pos_dist(mstate(g), us_ref(1515)) > 0.5:
            # Lock u1465 -> u1508, then u1502 -> u1515 across corner clip
            base_a = [list(p) for p in us_inps[1466:1509]]
            seg_a, _ = lock_segment(gen, g, s_u1465, base_a, 1508, iters=1200, seed=303, label="u1465->u1508")
            jc.restore_mutable(gen, g, s_u1465)
            for p in seg_a: g.step_game(GamePad(*p))
            for r in range(1509, 1516):
                g.step_game(GamePad(*us_inps[r]))
                st = mstate(g); ref = us_ref(r)
                print(f"  post-1508 u{r}: pos=({st[0]:.1f},{st[1]:.1f},{st[2]:.1f}) act={st[8]:#x} dp={pos_dist(st, ref):.2f}", flush=True)
            if pos_dist(mstate(g), us_ref(1515)) > 0.5:
                jc.restore_mutable(gen, g, s_u1465)
                for p in seg_a[:37]: g.step_game(GamePad(*p)) # u1465->u1502
                s_u1502 = jc.dump_mutable(gen, g)
                base_b = seg_a[37:] + [list(p) for p in us_inps[1509:1516]]
                seg_b, _ = lock_segment(gen, g, s_u1502, base_b, 1515, iters=2500, seed=304, w_pos=1.0, w_vel=2.0, label="u1502->u1515(clip)")
                seg_1465_1515 = seg_a[:37] + seg_b
            else:
                seg_1465_1515 = seg_a + [list(p) for p in us_inps[1509:1516]]
        else:
            seg_1465_1515 = [list(p) for p in us_inps[1466:1516]]
        ckpt["seg_1465_1515"] = seg_1465_1515
        json.dump(ckpt, open(CKPT_JSON, "w"))
    else:
        seg_1465_1515 = ckpt["seg_1465_1515"]

    jc.restore_mutable(gen, g, s_u1465)
    for p in seg_1465_1515: g.step_game(GamePad(*p))
    st1515 = mstate(g)
    print(f"At u1515: dp={pos_dist(st1515, us_ref(1515)):.4f} dv={vel_dist(st1515, us_ref(1515)):.4f} c={st1515[9]} pos=({st1515[0]:.1f},{st1515[1]:.1f},{st1515[2]:.1f}) act={st1515[8]:#x}", flush=True)

    # 7. Probe verbatim from u1515 to end (us_inps[1516:])!
    for r in range(1516, len(us_inps)):
        g.step_game(GamePad(*us_inps[r]))
        st = mstate(g)
        ref = us_ref(r)
        dp = pos_dist(st, ref)
        if r in (1525, 1550, 1600, 1650, 1654, 1700, 1750, 1798, 1805, 1850, 1862, 1863, 1864, 1893, 1898, 1900, 1925, 1926, 2030, 2031, 2111, 2132, 2150, 2151, 2266) or (dp > 15.0 and r % 25 == 0):
            print(f"  tail u{r:4d}: pos=({st[0]:7.1f},{st[1]:7.1f},{st[2]:7.1f}) dp={dp:6.1f} act={st[8]:#010x} c={st[9]:3d} st={st[10]:2d} lv={st[11]} (ref act={ref[8]:#x} c={ref[9]} st={ref[10]})", flush=True)

if __name__ == "__main__":
    main()
