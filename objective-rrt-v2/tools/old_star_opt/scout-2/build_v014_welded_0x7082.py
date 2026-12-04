#!/usr/bin/env python3
"""Build seed_v014_welded_0x7082_rel1075.m64 anchored on prefix_v013_fast_18266.m64 (-230f!):
  - Zero-cost L6A1 hub dial (296f, -8f vs fast2!) -> exact L24A2 rng=0x7082
  - Zero-cost r=813..826 dust dial -> dk=-8 -> BC#2 at (1120.0, 2560.0, 1569.8) (270.1u from RC#8!)
    AND BC#1 at (2059.8, 2556.0, -885.7) (right on the ramp at r=1077!)
  - Exact 3-stage ES+Lockstep recovery at r=926, r=965, r=1035 -> 0.00u error at r=1075 (c=88, rc=7)!
"""
import math, os, random, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = f"{BASE}/tools/old_star_opt/scout-2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def next_rng(r):
    if r == 0x560A: r = 0
    s0 = (r & 0xFF) << 8; s0 ^= r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) & 0xFFFF if (s0 & 1) == 0 else (s1 ^ 0x8180) & 0xFFFF

def main():
    t0 = time.time()
    idx = {}; r = 0
    for i in range(65536):
        if r in idx: break
        idx[r] = i; r = next_rng(r)
    CYCLE = len(idx)
    def sdist(a, b):
        d = (idx[b] - idx[a]) % CYCLE
        return d if d < CYCLE // 2 else d - CYCLE

    _, us_pads = jc.load_m64(jc.US_M64)
    _, v13_c = jc.load_m64(f"{BASE}/tools/jp_port/chain/v013.m64")
    _, fast2 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v014_wf_100c_s4_fast2.m64")
    hdr, v13f = jc.load_m64(f"{WORK}/prefix_v013_fast_18266.m64")
    hub_base = list(fast2[len(v13_c):18805])

    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jg = gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v13f: jg.step_game(p)

    # 296f hub -> exact L24A2 rng=0x7082 -> w_act=6 -> L24A1!
    hub_full = list(hub_base[:156])
    for p in hub_full: jg.step_game(p)
    for k in range(180):
        if sj.level == 24 and sj.area == 2: break
        if sj.level == 6 and sj.area == 1 and sj.action != 0x1300:
            bp = hub_base[min(156 + k, 174)]
            p = GamePad(0x8000 if k == 12 else bp.button, bp.stick_x, bp.stick_y)
        else:
            p = GamePad(0, 0, 0)
        jg.step_game(p); hub_full.append(p)
    assert sj.rng == 0x7082
    for _ in range(6): jg.step_game(GamePad(0,0,0)); hub_full.append(GamePad(0,0,0))
    for p in hub_base[260:304]:
        jg.step_game(p); hub_full.append(p)
        if sj.level == 24 and sj.area == 1: break
    assert sj.level == 24 and sj.area == 1
    print(f"Hub built: {len(hub_full)}f (L24A1 rng=0x{sj.rng:04x})", flush=True)

    wf = list(us_pads[18456:18456+1076])
    for r in range(813): jg.step_game(wf[r])
    sn813 = jc.dump_mutable(gen, jg)

    # Record US reference states at key checkpoints!
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:18456 + 813]: ug.step_game(p)
    us_ref = {}
    for r in range(813, 1076):
        ug.step_game(wf[r])
        if r in (826, 844, 925, 944, 964, 1024, 1044, 1075):
            us_ref[r + 1] = (su.pos, su.vel, su.yaw, su.lakitu_yaw, su.action, su.coins, su.red_coins)

    # Baseline JP rng at r=827
    for r in range(813, 827): jg.step_game(wf[r])
    base_rng827 = sj.rng

    rng = random.Random(123)

    # Stage 1: r=813..826 -> dk=-8 + match r=827 & r=845
    t_pos, t_vel, t_yaw, t_ly, t_act, _, _ = us_ref[827]
    t845_pos, t845_vel, *_ = us_ref[845]
    cur = [(wf[r].button, wf[r].stick_x, wf[r].stick_y) for r in range(813, 827)]
    cur[5] = (0, 0, 60); cur[6] = (0, 0, 60)
    def eval_14(seq14):
        jc.restore_mutable(gen, jg, sn813)
        for b, sx, sy in seq14: jg.step_game(GamePad(b, sx, sy))
        dk = sdist(base_rng827, sj.rng)
        dp = math.dist(sj.pos, t_pos); dv = math.dist(sj.vel, t_vel)
        dy = abs(((sj.yaw - t_yaw + 32768) % 65536) - 32768) / 500.0
        dly = abs(((sj.lakitu_yaw - t_ly + 32768) % 65536) - 32768) / 500.0
        ap = 0.0 if sj.action == t_act else 100.0
        dkp = 0.0 if dk == -8 else abs(dk + 8) * 8.0
        d845 = 0.0
        if dp < 3.0 and dk == -8:
            for r in range(827, 845): jg.step_game(wf[r])
            d845 = math.dist(sj.pos, t845_pos) * 0.5 + math.dist(sj.vel, t845_vel)
        return dp * 4.0 + dv * 4.0 + dy * 3.0 + dly * 2.0 + ap + dkp + d845
    bl = eval_14(cur)
    for it in range(1800):
        cand = list(cur); k = rng.randrange(14); b, sx, sy = cand[k]
        step = 14 if it < 500 else (4 if it < 1200 else 1)
        cand[k] = (b, max(-128, min(127, sx + rng.randint(-step, step))), max(-128, min(127, sy + rng.randint(-step, step))))
        l = eval_14(cand)
        if l < bl: cur, bl = cand, l
    arr14 = [GamePad(b, sx, sy) for b, sx, sy in cur]

    # Lockstep r=827..909
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:18456 + 827]: ug.step_game(p)
    jc.restore_mutable(gen, jg, sn813)
    for p in arr14: jg.step_game(p)
    ls1 = []
    ls = jc.LockstepSession(ug, 18456 + 827, jg, us_pads, jp_pads_out=ls1, prev_jp_btn=arr14[-1].button, jp_gen=gen)
    for r in range(827, 909): ls.step_once()
    sn909 = jc.dump_mutable(gen, jg)

    # Stage 2: ES r=909..925 -> r=926 & r=945
    t926_pos, t926_vel, _, _, t926_act, _, _ = us_ref[926]
    t945_pos, t945_vel, *_ = us_ref[945]
    cur17 = [(wf[r].button, wf[r].stick_x, wf[r].stick_y) for r in range(909, 926)]
    def eval17(s17):
        jc.restore_mutable(gen, jg, sn909)
        for b, sx, sy in s17: jg.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t926_pos); dv = math.dist(sj.vel, t926_vel)
        ap = 0.0 if sj.action == t926_act else 150.0
        d945 = 0.0
        if dp < 15.0:
            for r in range(926, 945): jg.step_game(wf[r])
            d945 = math.dist(sj.pos, t945_pos) * 0.5 + math.dist(sj.vel, t945_vel)
        return dp * 2.0 + dv * 2.0 + ap + d945
    bl17 = eval17(cur17)
    for it in range(1500):
        cand = list(cur17); k = rng.randrange(17); b, sx, sy = cand[k]
        step = 18 if it < 500 else (5 if it < 1100 else 2)
        cand[k] = (b, max(-128, min(127, sx + rng.randint(-step, step))), max(-128, min(127, sy + rng.randint(-step, step))))
        l = eval17(cand)
        if l < bl17: cur17, bl17 = cand, l
    arr17 = [GamePad(b, sx, sy) for b, sx, sy in cur17]

    # Stage 3: ES r=926..964 -> r=965
    jc.restore_mutable(gen, jg, sn909)
    for p in arr17: jg.step_game(p)
    sn926 = jc.dump_mutable(gen, jg)
    t965_pos, t965_vel, t965_yaw, _, t965_act, t965_c, _ = us_ref[965]
    cur39 = [(wf[r].button, wf[r].stick_x, wf[r].stick_y) for r in range(926, 965)]
    def eval39(s39):
        jc.restore_mutable(gen, jg, sn926)
        for b, sx, sy in s39: jg.step_game(GamePad(b, sx, sy))
        dp = math.dist(sj.pos, t965_pos); dv = math.dist(sj.vel, t965_vel)
        dy = abs(((sj.yaw - t965_yaw + 32768) % 65536) - 32768) / 500.0
        ap = 0.0 if sj.action == t965_act else 80.0
        cp = max(0, t965_c - sj.coins) * 40.0
        return dp * 3.0 + dv * 3.0 + dy * 2.0 + ap + cp
    bl39 = eval39(cur39)
    for it in range(1800):
        cand = list(cur39); k = rng.randrange(39); b, sx, sy = cand[k]
        step = 16 if it < 600 else (5 if it < 1300 else 2)
        cand[k] = (b, max(-128, min(127, sx + rng.randint(-step, step))), max(-128, min(127, sy + rng.randint(-step, step))))
        l = eval39(cand)
        if l < bl39: cur39, bl39 = cand, l
    arr39 = [GamePad(b, sx, sy) for b, sx, sy in cur39]

    # Lockstep r=965..1005
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:18456 + 965]: ug.step_game(p)
    jc.restore_mutable(gen, jg, sn926)
    for p in arr39: jg.step_game(p)
    ls2 = []
    ls = jc.LockstepSession(ug, 18456 + 965, jg, us_pads, jp_pads_out=ls2, prev_jp_btn=arr39[-1].button, jp_gen=gen)
    for r in range(965, 1005): ls.step_once()
    print(f"After LS2 r=1005: c={sj.coins}/{su.coins} rc={sj.red_coins}/{su.red_coins} dp={math.dist(sj.pos, su.pos):.2f}u", flush=True)
    sn1005 = jc.dump_mutable(gen, jg)

    # Stage 4: ES r=1005..1044 -> match BOTH c==88 AND dp45<5u!
    t1025_pos, t1025_vel, _, _, t1025_act, _, _ = us_ref[1025]
    t1045_pos, t1045_vel, _, _, _, t1045_c, _ = us_ref[1045]
    t1076_pos, t1076_vel, *_ = us_ref[1076]
    cur40 = [(wf[r].button, wf[r].stick_x, wf[r].stick_y) for r in range(1005, 1045)]
    def eval40(s40):
        jc.restore_mutable(gen, jg, sn1005)
        for i, (b, sx, sy) in enumerate(s40):
            jg.step_game(GamePad(b, sx, sy))
            if i == 19:
                dp25 = math.dist(sj.pos, t1025_pos) + math.dist(sj.vel, t1025_vel)
        dp45 = math.dist(sj.pos, t1045_pos) + math.dist(sj.vel, t1045_vel) * 2.0
        ap45 = 0.0 if sj.action == 0x010008a6 else 400.0
        cp = max(0, t1045_c - sj.coins) * 250.0 + max(0, 7 - sj.red_coins) * 500.0
        return dp25 * 0.25 + dp45 * 2.0 + ap45 + cp, dp45, sj.coins
    bl40, bd45, bc45 = eval40(cur40)
    for it in range(4500):
        cand = list(cur40)
        n_m = 1 if rng.random() < 0.7 else 2
        for _ in range(n_m):
            k = rng.randrange(40); b, sx, sy = cand[k]
            step = 24 if it < 1500 else (8 if it < 3000 else 2)
            cand[k] = (b, max(-128, min(127, sx + rng.randint(-step, step))), max(-128, min(127, sy + rng.randint(-step, step))))
        l, d45, c45 = eval40(cand)
        if l < bl40:
            cur40, bl40, bd45, bc45 = cand, l, d45, c45
            if d45 < 6.0 and c45 >= t1045_c: break
    print(f"Stage 4 matched: loss={bl40:.2f} dp45={bd45:.2f} c45={bc45}/{t1045_c}", flush=True)
    arr30 = [GamePad(b, sx, sy) for b, sx, sy in cur40]

    # Stage 5: Lockstep or ES on r=1045..1075 to land right at US r=1075 (2229, 2508, -980) with c=88, rc=7!
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:18456 + 1045]: ug.step_game(p)
    jc.restore_mutable(gen, jg, sn1005)
    for p in arr30: jg.step_game(p)
    sn1045 = jc.dump_mutable(gen, jg)
    tail_end = []
    ls3 = jc.LockstepSession(ug, 18456 + 1045, jg, us_pads, jp_pads_out=tail_end, prev_jp_btn=arr30[-1].button, jp_gen=gen)
    for r in range(1045, 1076): ls3.step_once()
    if not (sj.coins == 88 and sj.red_coins == 7 and math.dist(sj.pos, t1076_pos) < 80.0):
        cur31 = [(wf[r].button, wf[r].stick_x, wf[r].stick_y) for r in range(1045, 1076)]
        def eval31(s31):
            jc.restore_mutable(gen, jg, sn1045)
            for b, sx, sy in s31: jg.step_game(GamePad(b, sx, sy))
            return math.dist(sj.pos, t1076_pos) + math.dist(sj.vel, t1076_vel) * 2.0 + max(0, 88 - sj.coins) * 300.0 + max(0, 7 - sj.red_coins) * 300.0
        bl31 = eval31(cur31)
        for it in range(1500):
            cand = list(cur31); k = rng.randrange(31); b, sx, sy = cand[k]
            step = 18 if it < 600 else 5
            cand[k] = (b, max(-128, min(127, sx + rng.randint(-step, step))), max(-128, min(127, sy + rng.randint(-step, step))))
            l = eval31(cand)
            if l < bl31:
                cur31, bl31 = cand, l
                if bl31 < 15.0: break
        tail_end = [GamePad(b, sx, sy) for b, sx, sy in cur31]
        jc.restore_mutable(gen, jg, sn1045)
        for p in tail_end: jg.step_game(p)

    bcs = []
    for sl in range(240):
        off = jc.JP["gObjectPool"] + sl * 0x260
        if jc.read_u16(sj.base, off + 0x74) == 0: continue
        if (jc.read_u32(sj.base, off + 0x20C) & 0xFFFFFF) == 0x7f5380:
            x = jc.read_f32(sj.base, off + 0xA0); y = jc.read_f32(sj.base, off + 0xA4); z = jc.read_f32(sj.base, off + 0xA8)
            bcs.append((sl, round(x,1), round(y,1), round(z,1), round(math.hypot(x-1277,z-1350),1)))
    print(f"RESULT r=1075: pos={tuple(round(v,1) for v in sj.pos)} c={sj.coins} rc={sj.red_coins} bcs={bcs} ({time.time()-t0:.1f}s)", flush=True)
    assert sj.coins == 88 and sj.red_coins == 7 and sj.pos[1] > 2450
    seed_pads = list(v13f) + hub_full + wf[:813] + arr14 + ls1 + arr17 + arr39 + ls2 + arr30 + tail_end
    out_p = f"{WORK}/seed_v014_welded_0x7082_rel1075.m64"
    jc.save_m64(out_p, hdr, seed_pads)
    print(f"*** JACKPOT SAVED!! {out_p} len={len(seed_pads)} (hub={len(hub_full)}f, v14_so_far={len(seed_pads)-len(v13f)}f) ***", flush=True)

if __name__ == "__main__":
    main()
