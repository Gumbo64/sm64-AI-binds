#!/usr/bin/env python3
"""Finish Milestone-1 Closer V027 BBH:100c+S2 (30* -> 32* @ L26A1, cs_bbh=0x6f) from
nd=3787 (41,852f, 81c, North Yard, mgr_act=0) -> Shed Shaft + West MGR Door -> INSIDE MGR -> 32* @ L26A1!
Then verify continuously from Frame 0 on baserom.jp.z64!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/v027_m1")
RUN_A = os.path.join(OUT_DIR, "_work_67c_to_75c")
FAST30_M64 = os.path.join(BASE, "runs/pass2_compile/fast_30star_v026.m64")
ATLAS_SEARCH = os.path.join(BASE, "target/release/atlas_search")


def steer_pad(sj, tx, tz, btn=0, mag=80):
    mx, _, mz = sj.pos
    dx, dz = tx - mx, tz - mz
    target_yaw = math.atan2(dx, dz)
    cam_rad = sj.lakitu_yaw * (math.pi / 32768.0)
    diff = target_yaw - cam_rad
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def run_wps(g, sj, out, wps, max_f=700):
    wp_i = 0
    for step in range(max_f):
        if wp_i >= len(wps):
            break
        tx, tz, tol, desc, jump_mode = wps[wp_i]
        d = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
        if d < tol:
            print(f"    REACHED {desc} at {len(out)}f: pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) c={sj.coins}", flush=True)
            wp_i += 1
            if wp_i >= len(wps):
                break
            tx, tz, tol, desc, jump_mode = wps[wp_i]
        btn = 0
        if jump_mode == "jump" and sj.action == 0x04000440 and (step % 18 == 0):
            btn = 0x8000
        elif jump_mode == "lj" and sj.action == 0x04000440 and (step % 14 == 0):
            btn = 0x2000 | 0x8000
        p = steer_pad(sj, tx, tz, btn)
        g.step_game(p)
        out.append(p)
    return wp_i == len(wps)


def decode_node(tree_path, node_id):
    raw = open(tree_path, "rb").read()
    count = struct.unpack_from("<I", raw, 0)[0]
    pos = 4
    parents, chunks = [], []
    for _ in range(count):
        par, n = struct.unpack_from("<iI", raw, pos)
        pos += 8
        chunks.append(raw[pos:pos + 4 * n])
        pos += 4 * n
        parents.append(par)
    seq = []
    cur = node_id
    while cur >= 0:
        seq.append(chunks[cur])
        cur = parents[cur]
    seq.reverse()
    blob = b"".join(seq)
    return [GamePad(*struct.unpack_from(">Hbb", blob, off)) for off in range(0, len(blob), 4)]


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, fast30_pads = C.load_m64(FAST30_M64)

    # Decode nd=3787 (41,852f, 81c, North Yard, mgr_act=0) and nd=3895 (41,873f, 80c, y=-204 ground!)
    tree_path = os.path.join(RUN_A, "tree.bin")
    in_mgr_m64 = os.path.join(OUT_DIR, "_v027_m1_in_mgr_81c.m64")
    best_out = None

    wps_yard = [
        (-1000.0, -2700.0, 350.0, "NorthYard_Mid", "run"),
        (-2800.0, -2400.0, 350.0, "NW_Yard", "run"),
        (-3100.0, 1000.0, 400.0, "West_Yard", "run"),
        (-2200.0, 4500.0, 300.0, "Shed_Approach", "run"),
        (-2250.0, 5200.0, 220.0, "Shed_OpenSide", "run"),
        (-3150.0, 4950.0, 180.0, "Shed_ShaftDrop", "run"),
    ]
    wps_base = [
        (-30.0, 4800.0, 200.0, "Base_Door1_App", "run"),
        (0.0, 4659.0, 110.0, "Base_Door1", "run"),
        (0.0, 2099.0, 110.0, "Base_Door2", "run"),
        (-520.0, 1623.0, 180.0, "Corridor_South", "run"),
        (-1600.0, 1586.0, 160.0, "Jump_Slope_1586", "jump"),
        (-2220.0, 1550.0, 180.0, "Corridor_SW_Corner", "jump"),
        (-2180.0, 1050.0, 220.0, "Corridor_SW_Turn", "jump"),
        (-2150.0, 220.0, 180.0, "WestDoor_App", "run"),
        (-1996.0, 205.0, 110.0, "WestMGRDoor", "run"),
        (-1450.0, 280.0, 220.0, "INSIDE_MGR_ROOM", "run"),
    ]

    for nd in (3787, 3805, 3895, 4085, 3780):
        pads_in = decode_node(tree_path, nd)
        g = jp_gen.create_game()
        for p in pads_in:
            g.step_game(p)
        sj = C.FastState(g, C.JP)
        print(f"Trying nd={nd}: len={len(pads_in)} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)
        out = list(pads_in)
        if not run_wps(g, sj, out, wps_yard, max_f=800):
            print(f"  yard failed at pos={tuple(round(v,1) for v in sj.pos)}", flush=True)
            continue
        fell = False
        for _ in range(220):
            p = steer_pad(sj, -3150.0, 4950.0, 0) if sj.pos[1] > -500 else steer_pad(sj, -1500.0, 4800.0, 0)
            g.step_game(p)
            out.append(p)
            if sj.pos[1] < -2400:
                fell = True
                break
        if not fell:
            print("  shaft drop failed!", flush=True)
            continue
        if not run_wps(g, sj, out, wps_base, max_f=700):
            print(f"  basement failed at pos={tuple(round(v,1) for v in sj.pos)}", flush=True)
            continue
        print(f"  BOOM!! INSIDE MGR ROOM: len={len(out)} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}!", flush=True)
        best_out = out
        break

    if best_out is None:
        print("Failed to reach MGR room!")
        return

    C.save_m64(in_mgr_m64, hdr_jp, best_out)
    print(f"SAVED {in_mgr_m64} (len={len(best_out)})!", flush=True)

    # ===== STAGE C: 2.5m 1T nice-10 INSIDE MGR (81c!) -> 100c + Big Boo S2 -> 32* @ L26A1! =====
    atlas_c_path = os.path.join(OUT_DIR, "_atlas_c_mgr_81c_to_32.json")
    d_c = json.load(open(os.path.join(BASE, "tools/old_star_opt/scout-3/atlas_v027_mgr_active_to_32.json")))
    for ch in d_c["atlas"]["children"]:
        if ch.get("name") == "Course_BBH":
            ch["params"]["progress"] = {"kind": "thresholds", "steps": [{"max_y": -2000.0, "bonus": 110}]}
    json.dump(d_c, open(atlas_c_path, "w"), indent=2)

    run_c = os.path.join(OUT_DIR, "_work_mgr_81c_to_32")
    shutil.rmtree(run_c, ignore_errors=True)
    os.makedirs(run_c, exist_ok=True)
    best_c_m64 = os.path.join(run_c, "best.m64")
    env_c = dict(os.environ)
    env_c["RAYON_NUM_THREADS"] = "1"
    env_c["OSS_SAVE_BUDGET_MB"] = "256"
    env_c["OSS_MAX_SAVE_MB"] = "256"
    env_c["OSS_ROM"] = C.JP_ROM
    env_c["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env_c["OSS_TRIAL_GOAL"] = "stars:32@26.1"
    env_c["OSS_TRIAL_FROM"] = str(len(best_out))

    print(f"=== STAGE C: 2.5m 1T nice-10 MGR (81c) -> 32* @ L26A1 from {len(best_out)}f ===", flush=True)
    r_c = subprocess.run(
        ["nice", "-n", "10", ATLAS_SEARCH, atlas_c_path, "2.50", "1",
         "--seed", in_mgr_m64, "--out", run_c, "--export-m64", best_c_m64],
        cwd=BASE, env=env_c, capture_output=True, text=True, timeout=240
    )
    print(f"Stage C done in {time.time()-t0:.1f}s rc={r_c.returncode} exists={os.path.exists(best_c_m64)}", flush=True)
    for ln in r_c.stdout.splitlines()[-12:]:
        print("  ", ln, flush=True)

    if not os.path.exists(best_c_m64):
        print("Stage C did not export best.m64!")
        return

    # ===== STAGE D: Continuous Frame-0 JP WASM verification! =====
    hdr_out, pads_out = C.load_m64(best_c_m64)
    crc = struct.unpack("<I", hdr_out[0xE4:0xE8])[0]
    cc = struct.unpack("<H", hdr_out[0xE8:0xEA])[0]
    pref_ok = (pads_out[:len(fast30_pads)] == fast30_pads)
    g2 = jp_gen.create_game()
    s2 = C.FastState(g2, C.JP)
    for p in pads_out:
        g2.step_game(p)
    cs_bbh = s2.course_stars[4]
    dur = len(pads_out) - len(fast30_pads)
    out_final = os.path.join(OUT_DIR, "v027_fast30_32star.m64")
    print(f"\n=== STAGE D FRAME-0 CONTINUOUS JP VERIFY ===", flush=True)
    print(f"  len={len(pads_out)} (V027_dur={dur}f vs US 2874f: {dur-2874:+d}f, vs chain/v027 57304f: {len(pads_out)-57304:+d}f!)", flush=True)
    print(f"  crc=0x{crc:08x} cc=0x{cc:04x} fast30_prefix={pref_ok} end=L{s2.level}A{s2.area} stars={s2.stars} cs_bbh=0x{cs_bbh:02x} act={hex(s2.action)} rng=0x{s2.rng:04x}", flush=True)
    ok = (crc == 0x4EAA3D0E and cc == 0x004A and pref_ok and s2.stars == 32 and s2.level == 26 and s2.area == 1 and cs_bbh == 0x6F)
    if ok:
        shutil.copy2(best_c_m64, out_final)
        print(f">>> BOOOOOM!! V027 M1 PASS!! SAVED {out_final} <<<", flush=True)


if __name__ == "__main__":
    main()
