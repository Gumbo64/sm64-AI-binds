#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> ~+40..+80f, saving ~275..315f!):
At f=19940 in chain/v014.m64 (93c, 7rc, [1586, 2590, 108]):
  1. Check/kill nearby Piranha Plant (1822, 2560, -101) (+5c -> 98c) OR collect 5-coin line (1792, 2496, 1088..1600) (+5c -> 98c)
     OR kill Piranha Plant (689, 2560, 1845) (+5c -> 100c after RC#8)!
  2. Grab Red Coin #8 at (1277, 2600, 1350) (+2c -> 100c, 8/8 reds -> 100c star spawns immediately!).
  3. Grab 100c star (16*), drop straight to S4 Red Coin Star (4553, 320, 2457) (17*), exit cleanly to L6A1!
  4. Strict Frame-0 JP WASM verification + proper JP 0x400 header (0x4EAA3D0E/0x004A)!
"""
import json, math, os, shutil, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
PRE_LEN = 18496
US_VISIT_LEN = 1835
OLD_DELTA = 354


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def walk_to(g, sj, pads, tx, tz, tol=55.0, max_f=120, btn_every=0, btn_code=0x8000, stop_fn=None):
    for k in range(max_f):
        if stop_fn and stop_fn(sj):
            return True
        dx, dz = tx - sj.pos[0], tz - sj.pos[2]
        d = math.hypot(dx, dz)
        if d <= tol:
            return True
        sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz, mag=127.0 if d > 90 else 80.0)
        btn = btn_code if (btn_every and k % btn_every == 0) else 0
        p = GamePad(btn, sx, sy)
        g.step_game(p); pads.append(p)
    return False


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for f in range(19940): g.step_game(v14_pads[f])
    snap_19940 = jc.dump_mutable(jp_gen, g)

    # Test 1: Walk/punch (1822, 2560, -101) — is 0x7f6b60 a Piranha Plant (+5c) or a Thwomp/flower/tree?
    jc.restore_mutable(jp_gen, g, snap_19940); sj.refresh_base()
    p_test = []
    walk_to(g, sj, p_test, 1822, -101, tol=50, max_f=50, btn_every=10, btn_code=0x4000)
    print(f"Test (1822, -101) after {len(p_test)}f: c={sj.coins} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}")

    # Test 2: Walk/jump along 5-coin line (1792, 2496, 1088..1600) from f=19958 (landing on y=2560 at [1586, 2560, 651])!
    jc.restore_mutable(jp_gen, g, snap_19940); sj.refresh_base()
    for f in range(19940, 19958): g.step_game(v14_pads[f])
    snap_19958 = jc.dump_mutable(jp_gen, g)
    p2 = []
    # Jump/walk to (1792, 1088) -> (1792, 1600) -> (1277, 1350) RC#8!
    for tx, tz, mf in [(1792, 1088, 35), (1792, 1600, 40), (1277, 1350, 50)]:
        walk_to(g, sj, p2, tx, tz, tol=55, max_f=mf, btn_every=16, btn_code=0x8000)
        print(f"  After ({tx},{tz}) +{len(p2)}f: c={sj.coins} rc={sj.red_coins} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}")

    # Test 3: Also check what happens from f=19975 (ALREADY 95c, 8/8 reds at [1392, 2526, 1366]!)
    # If we steer slightly left/up at f=19965..19975 to stay on y=2560 and walk to (689, 2560, 1845) OR (1792, 2496, 1600)!
    jc.restore_mutable(jp_gen, g, snap_19958); sj.refresh_base()
    p3 = []
    walk_to(g, sj, p3, 1277, 1350, tol=55, max_f=45, btn_every=16, btn_code=0x8000, stop_fn=lambda s: s.red_coins == 8)
    print(f"Test 3 RC#8 +{len(p3)}f: c={sj.coins} rc={sj.red_coins} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}")
    # Wait out RC star spawn cutscene if time_stop!
    for _ in range(95):
        if sj.time_stop == 0 and sj.pos[1] > 2000:
            break
        g.step_game(GamePad(0, 0, 0)); p3.append(GamePad(0, 0, 0))
    # Now walk to (689, 2560, 1845) (0x7f6b60 #2) or (1254, 2586, 2299) (0x7f5350 coin ring!)
    for label, tx, tz in [("689_1845", 689, 1845), ("1254_2299", 1254, 2299), ("1600_2600", 1600, 2600)]:
        s_tmp = jc.dump_mutable(jp_gen, g)
        pt = []
        walk_to(g, sj, pt, tx, tz, tol=50, max_f=70, btn_every=15, btn_code=0x4000)
        print(f"  From RC#8 -> {label} +{len(pt)}f: c={sj.coins} rc={sj.red_coins} pos={[round(x,1) for x in sj.pos]}")
        jc.restore_mutable(jp_gen, g, s_tmp); sj.refresh_base()

if __name__ == "__main__":
    main()
