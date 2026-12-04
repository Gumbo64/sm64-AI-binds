#!/usr/bin/env python3
"""Fix 1-frame JP overshoot before DIALOG_58 (u+570..581) so V003 spawns Star 5 at US (3157,-4300,5127) and clears in <= 892f!"""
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

    U3_START = 6798; U3_END = 7690
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U3_START]: ug.step_game(p)
    sn_u3 = jc.dump_mutable(gen_u, ug)
    us_v3_rng, us_v3_gt = su.rng, su.gt

    # Print US u+565..582 so we know what action Mario is in when triggering DIALOG_58!
    for k in range(585):
        ug.step_game(us[U3_START + k])
        if 568 <= k <= 582:
            p = us[U3_START + k]
            print(f"  US u+{k:3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d}) pos=({su.pos[0]:7.1f},{su.pos[1]:7.1f},{su.pos[2]:7.1f}) fv={su.fvel:5.1f} act={su.action:08x} ts={su.time_stop}")
    tgt_pos = su.pos

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v2[:6770]: jg.step_game(p)
    sn_v2end = jc.dump_mutable(gen_j, jg)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_v3_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_v3_gt))
    for k in range(555): jg.step_game(us[U3_START + k])
    sn_j555 = jc.dump_mutable(gen_j, jg)

    # Sweep tiny stick/button tweaks on u+560..572 so JP freezes near US tgt_pos (3348.0, -4670.3, 4654.7)
    # AND replays LockstepSession to STAR 5!
    jc.restore_mutable(gen_u, ug, sn_u3)
    for k in range(573): ug.step_game(us[U3_START + k])
    sn_u573 = jc.dump_mutable(gen_u, ug)

    cands = []
    for k_edit in [560, 563, 565, 567, 568, 569, 570, 571]:
        for dur in [1, 2, 3, 5]:
            for btn_e in [0, 0x2000, 0x4000, 0x8000]:
                for sx_e, sy_e in [(0,0), (-127,0), (127,0), (0,-127), (0,127), (100,-100), (-100,100), (100,100), (-100,-100)]:
                    jc.restore_mutable(gen_j, jg, sn_j555)
                    pre = []
                    froze = False
                    for k in range(555, 582):
                        o = us[U3_START + k]
                        if k_edit <= k < k_edit + dur:
                            p = make_pad(btn_e, sx_e, sy_e)
                        else:
                            p = o
                        pre.append(p); jg.step_game(p)
                        if sj.action == 0x20001306:
                            froze = True; break
                    if not froze: continue
                    dp = math.dist(sj.pos, tgt_pos)
                    if dp < 35.0:
                        cands.append((dp, len(pre), k_edit, dur, btn_e, sx_e, sy_e, pre))
    cands.sort(key=lambda x: x[0])
    print(f"Found {len(cands)} freeze matches < 35u to US DIALOG_58 pos (top 8):")
    for c in cands[:8]:
        print(f"  dp={c[0]:5.1f} len={c[1]} edit=({c[2]}..{c[2]+c[3]-1}, {c[4]:04x}, {c[5]:4d},{c[6]:4d})")

    best_v3 = None
    for dp, plen, k_edit, dur, btn_e, sx_e, sy_e, pre in cands[:12]:
        jc.restore_mutable(gen_j, jg, sn_j555)
        for p in pre: jg.step_game(p)
        jc.restore_mutable(gen_u, ug, sn_u573)
        s2 = jc.LockstepSession(ug, U3_START + 573, jg, us, jp_gen=gen_j)
        done = None
        for step in range(360):
            s2.step_once()
            if sj.stars == 5 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926 and sj.action_timer == 1:
                done = 555 + len(pre) + len(s2.jp_pads)
                break
        if done is not None:
            print(f"  *** V003 CLEAR! dur={done}f ({done-892:+d}f vs US 892!) dp572={dp:.1f} edit=({k_edit}..{k_edit+dur-1}, {btn_e:04x}, {sx_e},{sy_e}) exit_rng=0x{sj.rng:04x} (rdist_0x4169={rdist(sj.rng, 0x4169)}) ***", flush=True)
            if best_v3 is None or done < best_v3[0]:
                best_v3 = (done, sj.rng, pre + list(s2.jp_pads), dp)
    if best_v3 is None:
        print("No direct lockstep clear on top 12!")
        return

    bdur, berng, btail, bdp = best_v3
    full_v3 = list(us[U3_START:U3_START + 555]) + btail
    print(f"\nBEST V003: dur={bdur}f ({bdur-892:+d}f vs US 892f!), exit_rng=0x{berng:04x}, rdist_0x4169={rdist(berng, 0x4169)}")
    # Test 16-GT invariance!
    gt_ok = 0; ex_rngs = set()
    for dgt in range(16):
        jc.restore_mutable(gen_j, jg, sn_v2end)
        jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_v3_rng))
        jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_v3_gt + dgt))
        for p in full_v3: jg.step_game(p)
        ok = (sj.stars == 5 and sj.course_stars[3] == 0x47 and sj.level == 6 and sj.area == 1)
        gt_ok += ok
        if ok: ex_rngs.add(f"0x{sj.rng:04x}")
    print(f"V003 GT invariance: {gt_ok}/16! exit_rngs={sorted(ex_rngs)[:6]}")
    with open(f"{BASE}/tools/old_star_opt/scout-2/v003_fast_pads.json", "w") as f:
        json.dump({"dur": bdur, "req_rng": us_v3_rng, "exit_rng": berng, "pads": [(p.button, p.stick_x, p.stick_y) for p in full_v3]}, f)

if __name__ == "__main__":
    main()
