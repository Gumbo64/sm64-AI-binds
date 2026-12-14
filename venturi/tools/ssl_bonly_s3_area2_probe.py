#!/usr/bin/env python3
"""Reproduce strict 1-bit SSL Area 2 (L8A2) live entry from
us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64 -> save verified .m64 ->
verify + dump all live L8A2 objects and probe initial movement!
"""
from __future__ import annotations

import os
import sys

HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools"))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_make_alt_seeds as seeds  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402
import ssl_bonly_s2_pyramid_milestones as pm  # noqa: E402

B_PAD = pm.B_PAD
N_PAD = pm.N_PAD
ACT2_SEED_LEN = 69382


def build_area2_entry():
    seed_path = os.path.join(
        HOST_VENTURI, "runs/ds_swarm/shared_notes/us_ssl_s2_bonly_pyramid_sw_ffg3_hp3ba_alt.m64"
    )
    hdr, base_inputs = seeds.load_m64(seed_path)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    for b, sx, sy in base_inputs:
        game.step_game(GamePad(b, sx, sy))

    suf: list[tuple[int, int, int]] = []

    def step_rec(p: bool) -> None:
        suf.append((jc.B_BTN, 0, 0) if p else (0, 0, 0))
        game.step_game(B_PAD if p else N_PAD)

    # 1. Lure FFG3 down & take physical KB (-0x200 -> 0x1ba, yaw=-169.44deg)
    for _ in range(40):
        step_rec(pm.optimal_b(scout.read_mario(game)))
    for _ in range(100):
        step_rec(False)
    for _ in range(55):
        step_rec(pm.optimal_b(scout.read_mario(game)))
    for f in range(250):
        st = scout.read_mario(game)
        step_rec(f >= 210 and pm.optimal_b(st))
        st2 = scout.read_mario(game)
        if st2["health"] == 0x1BA and st2["action"] in (0x0C400201, 0x0C400205, 0x00800380, 0x00800456):
            break

    # 2. Walk North onto South Face, apply bounce rollout sequence (6, None, 7, None, 8)
    #    - Bounce 1 (b=6) dives onto FFG3 -> ACT_TWIRLING kill (+1 coin -> hp=0x2ba)!
    #    - Bounces 2..5 align along South Face into Pyramid Entrance tunnel (-2048, 0, 56)!
    for _ in range(200):
        st = scout.read_mario(game)
        if st["action"] == 0x008C0453:
            break
        step_rec(pm.optimal_b(st))

    seq = (6, None, 7, None, 8)
    for b_val in seq:
        in_slide = True
        age = 0
        for f in range(450):
            st = scout.read_mario(game)
            if st["action"] == 0x008C0453:
                if not in_slide and f > 3:
                    break
                in_slide = True
                p = (b_val is not None and age == b_val)
                age += 1
            else:
                in_slide = False
                p = pm.optimal_b(st)
            step_rec(p)

    # 3. Walk down Pyramid Entrance tunnel into L8A2 warp (-2048, 0, 56)
    entered = False
    for f in range(600):
        st = scout.read_mario(game)
        if st["area"] == 2:
            entered = True
            print(f"Entered L8A2 at tunnel step f={f}, hp=0x{st['health']:x}!", flush=True)
            break
        step_rec(pm.optimal_b(st))
    assert entered, f"Did not enter L8A2! End state: {scout.read_mario(game)}"

    # Wait until grounded in L8A2 (IDLE/PANTING)
    for f in range(120):
        st = scout.read_mario(game)
        if st["action"] in (0x0C400201, 0x0C400205):
            break
        step_rec(False)

    all_inputs = base_inputs + suf
    for i in range(ACT2_SEED_LEN, len(all_inputs)):
        b, sx, sy = all_inputs[i]
        assert sx == 0 and sy == 0 and (b & ~jc.B_BTN) == 0, f"Illegal input at {i}: {(b, sx, sy)}"

    return hdr, all_inputs, suf, gen, game


def main() -> None:
    hdr, all_inputs, suf, gen, game = build_area2_entry()
    out_m64 = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s3_bonly_area2_entry_VERIFIED.m64")
    seeds.save_m64(out_m64, hdr, all_inputs)

    st = scout.read_mario(game)
    b_presses = sum(1 for i in range(ACT2_SEED_LEN, len(all_inputs)) if all_inputs[i][0] == jc.B_BTN)
    print(
        f"\n[SAVED L8A2 ENTRY] {out_m64}\n"
        f"  total={len(all_inputs)}f (SSL_Act2_suffix={len(all_inputs)-ACT2_SEED_LEN}f, B_presses={b_presses}, illegal=0)\n"
        f"  L{st['level']}A{st['area']} act={st['act']} pos=({st['pos'][0]:.1f}, {st['pos'][1]:.1f}, {st['pos'][2]:.1f}) "
        f"yaw={st['yaw']*180/32768:.2f}deg hp=0x{st['health']:x} coins={st['coins']} stars={st['stars']} "
        f"action={scout.act_name(st['action'])} rng=0x{st['rng']:04x} gt={st['gt']}",
        flush=True,
    )

    bhv_names = scout.load_bhv_names()
    objs = scout.scan_objects(game, bhv_names)
    print(f"\n[L8A2 ACTIVE OBJECTS ({len(objs)})]", flush=True)
    for o in sorted(objs, key=lambda x: (x["pos"][1], x["pos"][0])):
        print(
            f"  slot={o['slot']:3d} {o['name']:30s} pos=({o['pos'][0]:7.1f}, {o['pos'][1]:7.1f}, {o['pos'][2]:7.1f}) "
            f"act={o['act']:2d} bp=0x{o['bp']:08x}",
            flush=True,
        )

    # Probe pure optimal_b from L8A2 spawn!
    print("\n[PROBE optimal_b from L8A2 spawn]", flush=True)
    snap_a2 = jc.dump_mutable(gen, game)
    for step in range(400):
        s0 = scout.read_mario(game)
        p = pm.optimal_b(s0)
        game.step_game(B_PAD if p else N_PAD)
        s1 = scout.read_mario(game)
        if step % 20 == 0 or s1["action"] != s0["action"] or abs(s1["yaw"] - s0["yaw"]) > 100 or s1["health"] != s0["health"] or s1["coins"] != s0["coins"]:
            print(
                f"  f+{step+1:3d}: pos=({s1['pos'][0]:7.1f},{s1['pos'][1]:6.1f},{s1['pos'][2]:7.1f}) "
                f"yaw={s1['yaw']*180/32768:6.1f} fv={s1['fv']:5.1f} hp=0x{s1['health']:x} "
                f"coins={s1['coins']} act={scout.act_name(s1['action'])}",
                flush=True,
            )


if __name__ == "__main__":
    main()
