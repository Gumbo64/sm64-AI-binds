#!/usr/bin/env python3
"""Grab JP Star 5 obj[87] @ (3501.6, -4300.0, 4653.4) from j+771 via instant sideflip/wallkick/jump -> V003 ~895..905f!"""
import struct, sys, math, json
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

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
    _, v2 = jc.load_m64(f"{BASE}/runs/old_star_opt/tas120-explorer/v002_opt.m64")
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)

    U3_START = 6798
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U3_START]: ug.step_game(p)
    us_v3_rng, us_v3_gt = su.rng, su.gt

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v2[:6770]: jg.step_game(p)
    sn_v2end = jc.dump_mutable(gen_j, jg)

    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_v3_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_v3_gt))
    sess = jc.LockstepSession(ug, U3_START, jg, us, jp_gen=gen_j)
    while sess.u_idx < U3_START + 768:
        sess.step_once()
    j768 = len(sess.jp_pads)
    sn_j768 = jc.dump_mutable(gen_j, jg)
    # Check Mario yaw & camera yaw at t=3!
    for t in range(4): jg.step_game(make_pad(0, 0, 0))
    print(f"At t=4: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yw={sj.yaw} lyw={sj.lakitu_yaw} act={sj.action:08x}")
    # Star 5 is at (3501.6, -4300.0, 4653.4)!
    # Sweep: run/turn toward Star 5 (world angle atan2(dx, dz)), then Sideflip (or Backflip or Double Jump)!
    # Remember: stick -> world yaw = lakitu_yaw + atan2(sx, -sy).
    def stick_for_yaw(target_yaw, lyw, mag=127):
        ang = (target_yaw - lyw) * math.pi / 32768.0
        sx = int(round(mag * math.sin(ang)))
        sy = int(round(-mag * math.cos(ang)))
        return max(-128, min(127, sx)), max(-128, min(127, sy))

    tgt = (3501.6, -4300.0, 4653.4)
    best = None
    # Strategy 1: immediately turn & sideflip/jump toward tgt, OR wait t_run frames running toward tgt then sideflip/backflip/jump!
    for mode in ["turn_sideflip", "brake_jump", "crouch_backflip", "run_turn_sideflip"]:
        for t1 in range(2, 16):
            for t2 in range(t1 + 1, t1 + 14):
                for ang_off in [-3000, -1500, 0, 1500, 3000]:
                    jc.restore_mutable(gen_j, jg, sn_j768)
                    tail = []
                    grab_f = None
                    for t in range(45):
                        dx = tgt[0] - sj.pos[0]; dz = tgt[2] - sj.pos[2]
                        wyaw = int(round(math.atan2(dx, dz) * 32768.0 / math.pi)) + ang_off
                        btn = 0
                        if mode == "turn_sideflip":
                            # Keep sliding until t1, then push toward tgt (causes braking -> sideflip at t2!)
                            if t < t1:
                                sx, sy = 0, 0
                            elif t < t2:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw)
                            elif t < t2 + 12:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw); btn = 0x8000
                            else:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw)
                        elif mode == "crouch_backflip":
                            # Run toward tgt until t1, crouch (Z) at t1, backflip (Z+A) at t1+1..t2 while pushing toward tgt!
                            if t < t1:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw)
                            elif t == t1:
                                sx, sy = 0, 0; btn = 0x2000
                            elif t < t2:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw); btn = 0x2000 | 0x8000
                            else:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw)
                        elif mode == "brake_jump":
                            # Push away until t1, then toward tgt + A at t2
                            if t < t1:
                                sx, sy = stick_for_yaw(wyaw + 32768, sj.lakitu_yaw)
                            elif t == t1:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw)
                            elif t < t2:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw); btn = 0x8000
                            else:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw)
                        else: # run_turn_sideflip
                            # Run toward tgt until t1, reverse at t1..t1+2, sideflip at t2!
                            if t < t1:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw)
                            elif t < t2:
                                sx, sy = stick_for_yaw(wyaw + 32768, sj.lakitu_yaw)
                            elif t < t2 + 10:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw); btn = 0x8000
                            else:
                                sx, sy = stick_for_yaw(wyaw, sj.lakitu_yaw)
                        p = make_pad(btn, sx, sy); tail.append(p); jg.step_game(p)
                        if sj.stars == 5:
                            grab_f = j768 + len(tail)
                            break
                    if grab_f is not None:
                        if best is None or grab_f < best[0]:
                            best = (grab_f, mode, t1, t2, ang_off, tail)
    if best is None:
        print("No Star 5 grab in 45f! Checking closest approach:")
        return

    gf, bmode, bt1, bt2, bang, btail = best
    print(f"*** STAR 5 GRABBED @ j+{gf} (US=775 -> {gf-775:+d}f!!) mode={bmode} t1={bt1} t2={bt2} ang={bang} ***")
    jc.restore_mutable(gen_j, jg, sn_j768)
    for p in btail: jg.step_game(p)
    post = []
    for t in range(160):
        p = make_pad(0x8000 if t % 2 == 0 else 0, 0, 0)
        post.append(p); jg.step_game(p)
        if sj.level == 6 and sj.area == 1 and sj.action == 0x1926 and sj.action_timer == 1:
            break
    v3_pads = list(sess.jp_pads) + btail + post
    dur = len(v3_pads)
    print(f"*** V003 COMPLETE @ dur={dur}f (vs US 892f -> {dur-892:+d}f!!) L{sj.level}A{sj.area} st={sj.stars} ccm=0x{sj.course_stars[3]:02x} exit_rng=0x{sj.rng:04x} (US=0x4169, rdist={rdist(sj.rng, 0x4169)}) ***")

    # Test 16-GT invariance!
    gt_ok = 0; ex_rngs = set()
    for dgt in range(16):
        jc.restore_mutable(gen_j, jg, sn_v2end)
        jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_v3_rng))
        jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_v3_gt + dgt))
        for p in v3_pads: jg.step_game(p)
        ok = (sj.stars == 5 and sj.course_stars[3] == 0x47 and sj.level == 6 and sj.area == 1)
        gt_ok += ok
        if ok: ex_rngs.add(f"0x{sj.rng:04x}")
    print(f"V003 GT invariance: {gt_ok}/16! exit_rngs={sorted(ex_rngs)[:6]}")
    with open(f"{BASE}/tools/old_star_opt/scout-2/v003_fast_pads.json", "w") as f:
        json.dump({"dur": dur, "req_rng": us_v3_rng, "exit_rng": sj.rng, "pads": [(p.button, p.stick_x, p.stick_y) for p in v3_pads]}, f)

if __name__ == "__main__":
    main()
