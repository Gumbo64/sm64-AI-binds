#!/usr/bin/env python3
"""Steer 15u into Baby Penguin on u+391..399, align to US slide u+400..440, finish DIALOG_58 + 1-jump Star 5 grab -> V002+V003 ~3,488f!"""
import struct, sys, math, json
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def stick_for_yaw(target_yaw, lyw, mag=127):
    ang = (target_yaw - lyw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(ang))))), max(-128, min(127, int(round(-mag * math.cos(ang)))))

def rng_next(x):
    if x == 0x560a: x = 0
    s0 = (x & 0xff) << 8; s0 ^= x
    x = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ x; s1 = (s0 >> 1) ^ 0xff80
    return ((0x1ff4 if s1 == 0xaa55 else (s1 ^ 0x1ff4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xffff

_RNG_IDX = {}
_x = 0
for _i in range(65114):
    _RNG_IDX[_x] = _i; _x = rng_next(_x)
def rdist(a, b): return (_RNG_IDX[b] - _RNG_IDX[a]) % 65114

def main():
    _, us = jc.load_m64(jc.US_M64)
    hdr, seed = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/seed_v003_from_2590.m64")
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)

    U3_START = 6798
    # Record US trajectory u+390..580!
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U3_START]: ug.step_game(p)
    us_pos = {}; us_act = {}
    for k in range(600):
        ug.step_game(us[U3_START + k])
        us_pos[k] = su.pos; us_act[k] = su.action
        if 395 <= k <= 405:
            p = us[U3_START + k]
            print(f"US u+{k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({su.pos[0]:7.1f},{su.pos[1]:6.1f},{su.pos[2]:7.1f}) a={su.action:08x}")

    # Advance JP to u+385 (using seed[:7057] + us[U3_START+296 : U3_START+385])
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in seed: jg.step_game(p)
    v3_pre = list(seed[6761:]) # 296f L6A1->L5A2->L5A1
    for k in range(296, 385):
        p = us[U3_START + k]; v3_pre.append(p); jg.step_game(p)
    sn_385 = jc.dump_mutable(gen_j, jg)

    # Sweep 16 raw compass stick directions on [k_start..dive_k) (zero camera-yaw bug!) + dive_k=398..403!
    best_grab = None
    dirs = [(int(round(127*math.cos(a*math.pi/8))), int(round(127*math.sin(a*math.pi/8)))) for a in range(16)]
    for k_start in [393, 395, 397]:
        for dive_k in [398, 399, 400, 401, 402]:
            for sx_d, sy_d in dirs:
                jc.restore_mutable(gen_j, jg, sn_385)
                seg = []
                for k in range(385, 440):
                    uk = k if k < dive_k else (400 + (k - dive_k))
                    o = us[U3_START + uk]
                    btn, sx, sy = o.button, o.stick_x, o.stick_y
                    if k_start <= k < dive_k:
                        sx, sy = sx_d, sy_d
                        btn &= ~0x4000
                    p = make_pad(btn, sx, sy); seg.append(p); jg.step_game(p)
                held = struct.unpack_from("<I", jg.read_memory(jc.JP["gMarioStates"] + 0x7C, 4))[0]
                if held != 0 and sj.pos[1] < 3400:
                    dp440 = math.dist(sj.pos, us_pos[439])
                    if best_grab is None or dp440 < best_grab[0]:
                        best_grab = (dp440, sx_d, sy_d, k_start, dive_k, seg, sj.pos, sj.action)
    if best_grab is None:
        print("No midair dive grab! Checking u+398..404 baby pos on JP:")
        jc.restore_mutable(gen_j, jg, sn_385)
        for k in range(385, 405):
            jg.step_game(us[U3_START + k])
            if k >= 396:
                b = jg.read_memory(jc.JP["gObjectPool"] + 64*0x260, 0x260)
                bx, by, bz = struct.unpack_from("<fff", b, 0xA0)
                print(f"  JP u+{k}: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) a={sj.action:08x} | baby64=({bx:.1f},{by:.1f},{bz:.1f}) d={math.dist(sj.pos,(bx,by,bz)):.1f}")
        return

    dp440, bdsx, bdsy, bks, bbe, bseg, bpos, bact = best_grab
    print(f"\n*** GRABBED BABY PENGUIN! dp440={dp440:.1f} ds=({bdsx:+d},{bdsy:+d}) ks={bks} dive={bbe} act440={bact:08x} pos440={tuple(round(x,1) for x in bpos)} ***")

    # Replay from u+440 to Mother Penguin DIALOG_58 using US pads (with optional tiny PD to stay on US slide)!
    jc.restore_mutable(gen_j, jg, sn_385)
    for p in bseg: jg.step_game(p)
    sn_440 = jc.dump_mutable(gen_j, jg)

    # Try raw US u+440..576 first!
    mid = []
    dlg_f = None
    for k in range(440, 590):
        p = us[U3_START + k]; mid.append(p); jg.step_game(p)
        if dlg_f is None and sj.action == 0x20001306:
            dlg_f = len(v3_pre) + len(bseg) + len(mid)
            print(f"Reached DIALOG_58 @ rel={dlg_f} (US=573!) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f}")
            break
    if dlg_f is None:
        print(f"Did not reach DIALOG_58 raw! End @ u+590: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) a={sj.action:08x} (US={tuple(round(x,1) for x in us_pos[572])})")
        # Add simple PD steering on u+440..572 toward us_pos[k]!
        for kp in [0.6, 1.0, 1.5, 2.0]:
            jc.restore_mutable(gen_j, jg, sn_440)
            mid = []; dlg_f = None
            for k in range(440, 590):
                o = us[U3_START + k]
                ex = us_pos[k][0] - sj.pos[0]; ez = us_pos[k][2] - sj.pos[2]
                em = math.hypot(ex, ez)
                sx, sy = o.stick_x, o.stick_y
                if 2.0 < em < 400.0 and sj.time_stop == 0:
                    ang = math.atan2(ex, ez) - sj.lakitu_yaw * math.pi / 32768.0
                    c = min(45.0, kp * em)
                    sx = max(-128, min(127, int(round(sx + c * math.sin(ang)))))
                    sy = max(-128, min(127, int(round(sy - c * math.cos(ang)))))
                p = make_pad(o.button, sx, sy); mid.append(p); jg.step_game(p)
                if sj.action == 0x20001306:
                    dlg_f = len(v3_pre) + len(bseg) + len(mid)
                    print(f"PD kp={kp} reached DIALOG_58 @ rel={dlg_f} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f}")
                    break
            if dlg_f is not None: break
    if dlg_f is None:
        return

    # Mash A to close DIALOG_58 -> wait out ts=74 star spawn -> grab Star 5 ASAP!
    dlg_tail = []
    t = 0
    # 1. Close DIALOG_58
    while sj.time_stop != 0 and t < 90:
        p = make_pad(0x8000 if t % 2 == 0 else 0, 0, 0)
        dlg_tail.append(p); jg.step_game(p); t += 1
    print(f"DIALOG_58 closed @ rel={dlg_f + len(dlg_tail)} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) a={sj.action:08x}")
    # 2. Wait until ts=74 starts and ends!
    seen74 = False
    for t2 in range(180):
        p = make_pad(0, 0, 0); dlg_tail.append(p); jg.step_game(p)
        if sj.time_stop & 0x48: seen74 = True
        if seen74 and sj.time_stop == 0:
            break
    ts74_end_rel = dlg_f + len(dlg_tail)
    # Find Star 5 obj pos!
    star5_pos = None
    for i in range(240):
        b = jg.read_memory(jc.JP["gObjectPool"] + i*0x260, 0x260)
        if not (struct.unpack_from("<H", b, 0x74)[0] & 1): continue
        if struct.unpack_from("<I", b, 0x130)[0] == 0x1000:
            ox, oy, oz = struct.unpack_from("<fff", b, 0xA0)
            if ox > 2000:
                star5_pos = (ox, oy, oz)
    print(f"ts=74 ended @ rel={ts74_end_rel} M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) a={sj.action:08x} | Star5={tuple(round(x,1) for x in star5_pos) if star5_pos else None}")
    if star5_pos is None: return

    sn_post74 = jc.dump_mutable(gen_j, jg)
    # Sweep clean 1-jump / sideflip straight into star5_pos!
    best_st = None
    for walk_f in range(0, 10):
        for a_len in [6, 10, 14]:
            for ang_off in [-3000, -1500, 0, 1500, 3000]:
                jc.restore_mutable(gen_j, jg, sn_post74)
                grab = []
                for t3 in range(30):
                    dx = star5_pos[0] - sj.pos[0]; dz = star5_pos[2] - sj.pos[2]
                    wy = int(round(math.atan2(dx, dz) * 32768.0 / math.pi)) + ang_off
                    sx, sy = stick_for_yaw(wy, sj.lakitu_yaw)
                    btn = 0x8000 if walk_f <= t3 < walk_f + a_len else 0
                    p = make_pad(btn, sx, sy); grab.append(p); jg.step_game(p)
                    if sj.stars == 5:
                        gf = ts74_end_rel + len(grab)
                        if best_st is None or gf < best_st[0]:
                            best_st = (gf, walk_f, a_len, ang_off, grab)
                        break
    if best_st is None:
        print("1-jump missed; check star5_pos distance!")
        return

    gf, bwf, bal, bao, bgrab = best_st
    print(f"*** STAR 5 GRABBED @ rel={gf} (US=775 -> {gf-775:+d}f!!) wf={bwf} al={bal} ang={bao} ***")
    jc.restore_mutable(gen_j, jg, sn_post74)
    for p in bgrab: jg.step_game(p)
    exit_pads = []
    for t4 in range(160):
        p = make_pad(0x8000 if t4 % 2 == 0 else 0, 0, 0)
        exit_pads.append(p); jg.step_game(p)
        if sj.level == 6 and sj.area == 1 and sj.action == 0x1926 and sj.action_timer == 1:
            break
    v3_total = v3_pre + bseg + mid + dlg_tail + bgrab + exit_pads
    v3_dur = len(v3_total)
    full_m64 = list(seed[:6761]) + v3_total
    comb_dur = len(full_m64) - 4171
    print(f"\n*** BOOM!! V002+V003 COMPLETE!! ***")
    print(f"  V002 = 2,590f (+28f vs US 2,562f)")
    print(f"  V003 = {v3_dur}f ({v3_dur-892:+d}f vs US 892f)")
    print(f"  COMBINED V002+V003 = {comb_dur}f ({comb_dur-3454:+d}f vs US 3,454f!! SAVED {3572-comb_dur}f vs w23 3,572f!!)")
    print(f"  FINAL: len={len(full_m64)} L{sj.level}A{sj.area} st={sj.stars} ccm=0x{sj.course_stars[3]:02x} exit_rng=0x{sj.rng:04x} (rdist_0x4169={rdist(sj.rng, 0x4169)})")
    jc.save_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64", hdr, full_m64)
    print(f"  Saved runs/old_star_opt/scout-2/v002_v003_welded_fast.m64!")

if __name__ == "__main__":
    main()
