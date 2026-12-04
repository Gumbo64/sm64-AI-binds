#!/usr/bin/env python3
"""Build exact world-record-pace L6A2 -> L14A1 entry seeds from tools/jp_port/chain/v100.m64 (145,950f)
using 7310M's exact 30f sideflip-dive into the TTC clock (camera-rotated for JP):
  - RANDOM(2)  x Act 1 / Act 2 (+0f clock wait vs US 7310M!)
  - FAST(1)    x Act 1 / Act 2 (+22f clock wait, 100% RNG-FREE!)
  - STOPPED(3) x Act 1 / Act 2 (+86f clock wait, 100% RNG-FREE!)
"""
import ctypes
import json
import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

CHAIN_DIR = os.path.join(BASE, "tools/jp_port/chain")
OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_exact")


def read_ttc_speed(sj):
    return int(ctypes.c_int16.from_address(sj.base + jc.JP["gTTCSpeedSetting"]).value)


def rotate_stick(sx, sy, d_yaw_u16):
    if sx == 0 and sy == 0:
        return 0, 0
    rad = (d_yaw_u16 & 0xFFFF) * (2.0 * math.pi / 65536.0)
    c, s = math.cos(rad), math.sin(rad)
    # World direction is rotated by cam_yaw: to preserve world dir when cam increases by d_yaw,
    # rotate stick by +d_yaw (verify empirically: w2s has sx=ux*cos-uz*sin, sy=-ux*sin-uz*cos -> stick rotates by +d_yaw!)
    nsx = int(round(sx * c + sy * s))
    nsy = int(round(-sx * s + sy * c))
    return max(-127, min(127, nsx)), max(-127, min(127, nsy))


def extract_us_sideflip(us_gen, us_pads, u0=120200):
    g = us_gen.create_game()
    su = jc.FastState(g, jc.US)
    for f in range(u0):
        g.step_game(us_pads[f])
    seq = []
    for f in range(u0, 120235):
        cam = su.lakitu_yaw
        p = us_pads[f]
        seq.append((p, cam))
        g.step_game(p)
    return seq


def run_from_idle(jp_gen, g, sj, snap_idle, pads_idle, start_f, wait_idle_f, us_seq, act_num, rot_sign=1):
    jc.restore_mutable(jp_gen, g, snap_idle)
    sj.refresh_base()
    pads = list(pads_idle)

    for _ in range(wait_idle_f):
        p = GamePad(0, 0, 0)
        g.step_game(p)
        pads.append(p)

    portal_dt = None
    for p_us, us_cam in us_seq:
        if sj.level == 14:
            break
        if sj.action == 0x1300 and sj.level == 6:
            if portal_dt is None:
                portal_dt = len(pads) - start_f
            p = GamePad(0, 0, 0)
        else:
            dy = rot_sign * ((sj.lakitu_yaw - us_cam) & 0xFFFF)
            sx, sy = rotate_stick(p_us.stick_x, p_us.stick_y, dy)
            p = GamePad(p_us.button, sx, sy)
        g.step_game(p)
        pads.append(p)

    as_k = 0
    for _ in range(150):
        if sj.level == 14 and sj.area == 1 and not sj.act_select:
            break
        if sj.action == 0x1300 and sj.level == 6 and portal_dt is None:
            portal_dt = len(pads) - start_f
        if sj.level == 14 and sj.act_select:
            cur_idx = int(ctypes.c_int8.from_address(sj.base + jc.JP["sSelectableStarIndex"]).value)
            t_as = int(ctypes.c_int16.from_address(sj.base + jc.JP["sActSelectorMenuTimer"]).value)
            if cur_idx < act_num - 1 and t_as >= 1:
                p = GamePad(0, 127 if (as_k % 2 == 0) else 0, 0)
            elif cur_idx > act_num - 1 and t_as >= 1:
                p = GamePad(0, -127 if (as_k % 2 == 0) else 0, 0)
            elif cur_idx == act_num - 1:
                p = GamePad(0x8000 if (as_k % 2 == 0) else 0, 0, 0)
            else:
                p = GamePad(0, 0, 0)
            as_k += 1
        else:
            p = GamePad(0, 0, 0)
        g.step_game(p)
        pads.append(p)

    ok = sj.level == 14 and sj.area == 1 and not sj.act_select
    act_loaded = int(ctypes.c_int16.from_address(sj.base + jc.JP["gCurrActNum"]).value)
    return pads, {
        "ok": ok and act_loaded == act_num,
        "wait_idle_f": wait_idle_f,
        "portal_dt": portal_dt,
        "hub_dur": len(pads) - start_f,
        "ttc_speed": read_ttc_speed(sj),
        "act_num": act_loaded,
        "rng": f"0x{sj.rng:04x}",
        "pos": [round(float(x), 1) for x in sj.pos],
    }


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))
    _, v100 = jc.load_m64(os.path.join(CHAIN_DIR, "v100.m64"))
    start_f = len(v100)

    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    pads_idle = list(v100)
    for p in pads_idle:
        g.step_game(p)
    for _ in range(190):
        if sj.action == 0x0C400201 and not sj.in_save_menu():
            break
        p = jc.save_menu_mash_pad(sj, pads_idle[-1].button) if sj.in_save_menu() else GamePad(0, 0, 0)
        g.step_game(p)
        pads_idle.append(p)
    snap_idle = jc.dump_mutable(jp_gen, g)
    print(f"JP L6A2 ACT_IDLE at dt={len(pads_idle)-start_f}f pos={[round(x,1) for x in sj.pos]} cam={sj.lakitu_yaw} rng=0x{sj.rng:04x}", flush=True)

    us_seq = None
    rot_sign = 0
    for u0 in (120199, 120200, 120201, 120202):
        cand_seq = extract_us_sideflip(us_gen, us_pads, u0=u0)
        _, info = run_from_idle(jp_gen, g, sj, snap_idle, pads_idle, start_f, 0, cand_seq, 1, rot_sign=0)
        print(f"  u0={u0}: ok={info['ok']} hub_dur={info['hub_dur']} portal_dt={info['portal_dt']} spd={info['ttc_speed']} pos={info['pos']}", flush=True)
        if info["ok"]:
            us_seq = cand_seq
            break
    assert us_seq is not None, "Could not enter TTC clock with 7310M sideflip!"

    found = {}
    for w in range(0, 140):
        _, info = run_from_idle(jp_gen, g, sj, snap_idle, pads_idle, start_f, w, us_seq, 1, rot_sign=0)
        if not info["ok"]:
            _, info = run_from_idle(jp_gen, g, sj, snap_idle, pads_idle, start_f, w, us_seq, 1, rot_sign=1)
        if info["ok"] and info["ttc_speed"] not in found:
            found[info["ttc_speed"]] = (w, info)
            print(f"Earliest speed={info['ttc_speed']}: w={w} hub_dur={info['hub_dur']}f (vs US 312f: {info['hub_dur']-312:+d}f) portal_dt={info['portal_dt']} rng={info['rng']}", flush=True)
        if len(found) == 4:
            break

    names = {2: "random2", 1: "fast1", 3: "stopped3"}
    summary = {}
    for spd in (2, 1, 3):
        if spd not in found:
            print(f"WARNING: speed={spd} not found in w=0..139!", flush=True)
            continue
        best_w = found[spd][0]
        pads, info = run_from_idle(jp_gen, g, sj, snap_idle, pads_idle, start_f, best_w, us_seq, 1, rot_sign=0)
        if not info["ok"]:
            pads, info = run_from_idle(jp_gen, g, sj, snap_idle, pads_idle, start_f, best_w, us_seq, 1, rot_sign=1)
        assert info["ok"] and info["ttc_speed"] == spd, f"Failed spd={spd}: {info}"
        key = f"seed_{names[spd]}_act1"
        path = os.path.join(OUT_DIR, f"_{key}.m64")
        jc.save_m64(path, hdr_jp, pads)
        summary[key] = info
        print(f"  SAVED {key}: hub_dur={info['hub_dur']}f (vs US 312f: {info['hub_dur']-312:+d}f) portal_dt={info['portal_dt']} spd={spd} act={info['act_num']} rng={info['rng']}", flush=True)

    with open(os.path.join(OUT_DIR, "_seeds_info.json"), "w") as f:
        json.dump(summary, f, indent=2)


if __name__ == "__main__":
    main()
