#!/usr/bin/env python3
import sys, json, math
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc

def rstep(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x; s1 = (s0 >> 1) ^ 0xFF80
    return ((0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF

IDX = {}
_x = 0
for _i in range(65114):
    IDX[_x] = _i
    _x = rstep(_x)

def steer_to(s, tx, tz, mag=127.0):
    yaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    cam_rad = (s.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    sx = int(max(-127, min(127, round(-mag * math.sin(rel)))))
    sy = int(max(-127, min(127, round(mag * math.cos(rel)))))
    return sx, sy

gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
bridges = json.loads((OUT / "hub_bridges_2f.json").read_text())
_, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
_, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
_, p84 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v084.m64"))
_, p85 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v085.m64"))
_, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
_, s1_88 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-1/v088_opt.m64"))
c88 = s1_88[len(p86) + 431:]

# 1. Fix Bridge 3 (THI -> WDW) to enter WDW painting at MID water (paintY ~ 1410..1500) and verify + c88!
b3_old = bridges["thi_to_wdw"]["pads"]
g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in p76: g.step_game(p)
r_b3_0 = IDX[s.rng]
b3_pre = []
for p in b3_old:
    if s.pos[2] < 140.0 and abs(s.pos[0] + 659.0) < 400.0 and s.pos[1] <= 1205.0:
        break
    g.step_game(jc.GamePad(*p))
    b3_pre.append(tuple(p))
snap_b3 = jc.dump_mutable(gen, g)
print(f"b3 cut at len={len(b3_pre)} pos={[round(x,1) for x in s.pos]}", flush=True)

best_b3 = None
for jump_z in (120.0, 90.0, 60.0, 30.0, 0.0, -30.0, -60.0):
    for hold_a in (8, 12, 16, 20):
        jc.restore_mutable(gen, g, snap_b3)
        pads = []
        jumped = 0
        paint_y = None
        entered = False
        for _ in range(220):
            if s.level == 11:
                entered = True
                break
            prev_act = s.action
            prev_y = s.pos[1]
            sx, sy = steer_to(s, -600.0, -250.0, 127.0)
            btn = 0
            if jumped == 0 and s.pos[2] <= jump_z and s.pos[1] <= 1204.0:
                btn = jc.A_BTN
                jumped = 1
            elif 0 < jumped < hold_a:
                btn = jc.A_BTN
                jumped += 1
            pad = (btn, sx, sy)
            g.step_game(jc.GamePad(*pad))
            pads.append(pad)
            if s.action == 0x1300 and prev_act != 0x1300:
                paint_y = prev_y
        if entered and paint_y is not None and 1385.0 <= paint_y <= 1530.0:
            drng = (IDX[s.rng] - r_b3_0) % 65114
            # Test + c88!
            for p in c88: g.step_game(p)
            ok = (s.level == 6 and s.area == 2 and s.course_stars[10] == 0x01 and s.action in (0x1926, 0x192d))
            print(f"  jump_z={jump_z:5.1f} hold={hold_a:2d} paintY={paint_y:6.1f} len={len(b3_pre)+len(pads)} drng={drng} +c88 ok={ok} (lv={s.level} act={s.action:#x} wdw={s.course_stars[10]:#04x})", flush=True)
            if ok and (best_b3 is None or len(pads) < best_b3[0]):
                best_b3 = (len(pads), b3_pre + pads, drng, paint_y)
                break
    if best_b3 is not None:
        break

if best_b3 is not None:
    _, full_b3, drng_b3, py_b3 = best_b3
    bridges["thi_to_wdw"] = {"pads": [list(p) for p in full_b3], "len": len(full_b3), "drng": drng_b3, "paint_y": round(py_b3, 1)}
    (OUT / "hub_bridges_2f.json").write_text(json.dumps(bridges))
    print(f"SAVED Bridge 3 (thi_to_wdw): len={len(full_b3)} drng={drng_b3} paintY={py_b3:.1f} (+c88 VERIFIED!)", flush=True)

# 2. Test V084 post-Bully step-aside + wait w frames + walk-into-star!
g0 = gen.create_game(); s0 = jc.FastState(g0, jc.JP)
for p in p83: g0.step_game(p)
v84 = p84[len(p83):]
for k in range(512): g0.step_game(v84[k])
snap84 = jc.dump_mutable(gen, g0)
print("\n=== V084 step-aside snow-wait test ===", flush=True)
for wait_f in (0, 20, 50, 80, 120):
    jc.restore_mutable(gen, g0, snap84)
    r_start = IDX[s0.rng]
    # Walk away to (350, -4550) for 25 frames so we don't touch the star when it spawns!
    for _ in range(25):
        sx, sy = steer_to(s0, 350.0, -4550.0, 127.0)
        g0.step_game(jc.GamePad(0, sx, sy))
    for _ in range(wait_f):
        g0.step_game(jc.GamePad(0, 0, 0))
    got = False
    walk_f = 0
    for f in range(300):
        sx, sy = steer_to(s0, 154.6, -4377.9, 127.0)
        btn = jc.A_BTN if (f % 20 == 8 and s0.pos[1] < 1360) else 0
        g0.step_game(jc.GamePad(btn, sx, sy))
        walk_f += 1
        if s0.course_stars[9] & 0x02:
            got = True
            break
    if got:
        for _ in range(200):
            g0.step_game(jc.GamePad(0, 0, 0))
            if s0.level == 6 and s0.action in (0x1926, 0x192d):
                break
    dr = (IDX[s0.rng] - r_start) % 65114
    print(f"  V084 wait={wait_f:3d}f -> got={got} walk={walk_f:3d}f lv={s0.level}A{s0.area} act={s0.action:#x} sl={s0.course_stars[9]:#04x} rng={s0.rng:#06x} (+{dr:5d}t)", flush=True)

# 3. Test V086 (SL:S4 Whirlpool) pre-box wait or post-box step-aside!
g1 = gen.create_game(); s1 = jc.FastState(g1, jc.JP)
for p in p85: g1.step_game(p)
v86 = p86[len(p85):]
print("\n=== V086 k=515..555 ===", flush=True)
for k in range(555):
    g1.step_game(v86[k])
    if k >= 515 and k % 4 == 0:
        print(f"  k={k} act={s1.action:#x} pos={[round(x,1) for x in s1.pos]} fvel={s1.fvel:.1f}", flush=True)

# Try stepping aside at k=542 (right after breaking the !-box at (-4757.6, 1129.9, 5951.7)!)
g2 = gen.create_game(); s2 = jc.FastState(g2, jc.JP)
for p in p85: g2.step_game(p)
for k in range(542): g2.step_game(v86[k])
snap86 = jc.dump_mutable(gen, g2)
print("\n=== V086 step-aside snow-wait test (cut at k=542) ===", flush=True)
for wait_f in (0, 20, 50, 80):
    jc.restore_mutable(gen, g2, snap86)
    r_start = IDX[s2.rng]
    # Walk away along platform to (-4580, 5800) for 20 frames
    for _ in range(20):
        sx, sy = steer_to(s2, -4580.0, 5800.0, 127.0)
        g2.step_game(jc.GamePad(0, sx, sy))
    for _ in range(wait_f):
        g2.step_game(jc.GamePad(0, 0, 0))
    got = False
    walk_f = 0
    for f in range(300):
        sx, sy = steer_to(s2, -4757.6, 5951.7, 127.0)
        btn = jc.A_BTN if (f % 20 == 8 and s2.pos[1] < 1060) else 0
        g2.step_game(jc.GamePad(btn, sx, sy))
        walk_f += 1
        if s2.course_stars[9] & 0x08:
            got = True
            break
    if got:
        for _ in range(200):
            g2.step_game(jc.GamePad(0, 0, 0))
            if s2.level == 6 and s2.action in (0x1926, 0x192d):
                break
    dr = (IDX[s2.rng] - r_start) % 65114
    print(f"  V086 wait={wait_f:3d}f -> got={got} walk={walk_f:3d}f lv={s2.level}A{s2.area} act={s2.action:#x} sl={s2.course_stars[9]:#04x} rng={s2.rng:#06x} (+{dr:5d}t)", flush=True)
