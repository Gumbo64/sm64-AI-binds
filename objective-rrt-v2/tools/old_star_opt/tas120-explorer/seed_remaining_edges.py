#!/usr/bin/env python3
"""Fast pure-Python seed builder for the 6 remaining #195 hub edges:
  1. 3f_ttc_to_wmotr  (exact 269f replay from chain/v106 -> L31A1!)
  2. bsmt_ssl_to_lll  (v058 -> hallway -> LLL painting -> L22A1!)
  3. bsmt_lll_to_hmc  (v052 -> HMC door -> HMC metal pool -> L7A1!)
  4. 3f_ttc_to_rr     (v100 -> [-1488, 2253, 7217] -> sideflip/wallkick -> RR L15A1!)
  5. 3f_rr_to_wmotr   (v097 -> drop -> [+973, 2253, 6330] -> wallkick -> WMotR L31A1!)
  6. 3f_wmotr_to_rr   (v106 -> drop -> [-1488, 2253, 7217] -> wallkick -> RR L15A1!)
"""
import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

CHAIN_DIR = os.path.join(BASE, "tools/jp_port/chain")
OUT_ROOT = os.path.join(BASE, "runs/hub_matrix/tas120-explorer")


def w2s(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    n = math.hypot(dx, dz)
    if n < 1e-6:
        return 0, 0
    ux, uz = dx / n, dz / n
    c, s = math.cos(cam_rad), math.sin(cam_rad)
    sx = int(round(mag * (ux * c - uz * s)))
    sy = int(round(mag * (-ux * s - uz * c)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def clear_save_menu(g, sj, pads, max_f=190):
    for k in range(max_f):
        if sj.action == 0x0C400201 and not sj.in_save_menu():
            return True
        if sj.in_save_menu():
            p = jc.save_menu_mash_pad(sj, pads[-1].button if pads else 0)
        else:
            p = GamePad(0, 0, 0)
        g.step_game(p)
        pads.append(p)
    return True


def walk_waypoints(g, sj, pads, waypoints, target_L, target_A, jump_at_last=False, max_per_wp=140):
    for wi, (tx, tz, tol) in enumerate(waypoints):
        is_last = (wi == len(waypoints) - 1)
        for k in range(max_per_wp):
            if sj.level == target_L and sj.area == target_A:
                return True
            if sj.level == target_L and sj.act_select:
                p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
                g.step_game(p); pads.append(p)
                continue
            if sj.level == target_L or sj.action in (0x1300, 0x1320, 0x1321):
                p = GamePad(0, 0, 0)
                g.step_game(p); pads.append(p)
                continue
            dx, dz = tx - sj.pos[0], tz - sj.pos[2]
            d = math.hypot(dx, dz)
            if not is_last and d <= tol:
                break
            sx, sy = w2s(sj.lakitu_yaw, dx, dz, 127.0)
            btn = 0
            if is_last and jump_at_last and d < 350 and sj.action == 0x04000440 and (k % 18 == 0):
                btn = 0x8000
            p = GamePad(btn, sx, sy)
            g.step_game(p); pads.append(p)
    # Finish Act Select if entered target_L
    for k in range(180):
        if sj.level == target_L and sj.area == target_A:
            return True
        if sj.level == target_L and sj.act_select:
            p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        else:
            p = GamePad(0, 0, 0)
        g.step_game(p); pads.append(p)
    return sj.level == target_L and sj.area == target_A


def main():
    os.makedirs(OUT_ROOT, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))

    # 1. 3f_ttc_to_wmotr: exact 269f replay from v106[len(v105):] onto v100.m64!
    _, v100 = jc.load_m64(os.path.join(CHAIN_DIR, "v100.m64"))
    _, v105 = jc.load_m64(os.path.join(CHAIN_DIR, "v105.m64"))
    _, v106 = jc.load_m64(os.path.join(CHAIN_DIR, "v106.m64"))
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(v100)
    for p in pads: g.step_game(p)
    for p in v106[len(v105):len(v105)+280]:
        g.step_game(p); pads.append(p)
        if sj.level == 31 and sj.area == 1:
            break
    assert sj.level == 31 and sj.area == 1
    p_wmotr = os.path.join(OUT_ROOT, "3f_ttc_to_wmotr.m64")
    jc.save_m64(p_wmotr, hdr_jp, pads)
    print(f"[1] 3f_ttc_to_wmotr SAVED: dur={len(pads)-len(v100)}f L{sj.level}A{sj.area} pos={[round(x,1) for x in sj.pos]}", flush=True)

    # 2. bsmt_ssl_to_lll: v058.m64 -> hallway -> LLL painting [-1382, -3942] -> L22A1!
    _, v058 = jc.load_m64(os.path.join(CHAIN_DIR, "v058.m64"))
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(v058)
    for p in pads: g.step_game(p)
    clear_save_menu(g, sj, pads)
    ok = walk_waypoints(
        g, sj, pads,
        [(-2850, -1950, 120), (-2650, -2780, 140), (-1500, -3050, 140), (-1382, -3700, 120), (-1382, -4020, 60)],
        22, 1, jump_at_last=True, max_per_wp=160,
    )
    print(f"[2] bsmt_ssl_to_lll: ok={ok} dur={len(pads)-len(v058)}f L{sj.level}A{sj.area} pos={[round(x,1) for x in sj.pos]}", flush=True)
    if ok:
        jc.save_m64(os.path.join(OUT_ROOT, "bsmt_ssl_to_lll.m64"), hdr_jp, pads)

    # 3. bsmt_lll_to_hmc: v052.m64 -> HMC door [1150, -2620] -> [2100, -1770] -> HMC metal pool [2483, -2662] -> L7A1!
    _, v052 = jc.load_m64(os.path.join(CHAIN_DIR, "v052.m64"))
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(v052)
    for p in pads: g.step_game(p)
    clear_save_menu(g, sj, pads)
    ok = walk_waypoints(
        g, sj, pads,
        [(-640, -3145, 160), (0, -2650, 150), (750, -2650, 120), (1450, -2600, 150), (1550, -1900, 160), (2150, -1800, 150), (2483, -2450, 100), (2483, -2662, 60)],
        7, 1, jump_at_last=True, max_per_wp=180,
    )
    print(f"[3] bsmt_lll_to_hmc: ok={ok} dur={len(pads)-len(v052)}f L{sj.level}A{sj.area} pos={[round(x,1) for x in sj.pos]}", flush=True)
    if ok:
        jc.save_m64(os.path.join(OUT_ROOT, "bsmt_lll_to_hmc.m64"), hdr_jp, pads)

    # 4..6: Save mid-floor launchpad seeds for 3f_ttc_to_rr, 3f_rr_to_wmotr, 3f_wmotr_to_rr
    # (walking right to the foot of the RR or WMotR wallkick pillar so Drop-1 --guide-m64 finishes in 15s!)
    # 4. 3f_ttc_to_rr launchpad: v100 -> [-1488, 2253, 7217]
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(v100)
    for p in pads: g.step_game(p)
    clear_save_menu(g, sj, pads)
    walk_waypoints(g, sj, pads, [(-1488, 7200, 100)], 15, 1, max_per_wp=70)
    jc.save_m64(os.path.join(OUT_ROOT, "_seed_3f_ttc_to_rr.m64"), hdr_jp, pads)
    print(f"[4] _seed_3f_ttc_to_rr: dt={len(pads)-len(v100)}f pos={[round(x,1) for x in sj.pos]}", flush=True)

    # 5. 3f_rr_to_wmotr launchpad: v097 -> drop off RR ledge -> [+973, 2253, 6330]
    _, v097 = jc.load_m64(os.path.join(CHAIN_DIR, "v097.m64"))
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(v097)
    for p in pads: g.step_game(p)
    clear_save_menu(g, sj, pads)
    walk_waypoints(g, sj, pads, [(-2100, 5900, 180), (-500, 6200, 220), (973, 6330, 120)], 31, 1, max_per_wp=110)
    jc.save_m64(os.path.join(OUT_ROOT, "_seed_3f_rr_to_wmotr.m64"), hdr_jp, pads)
    print(f"[5] _seed_3f_rr_to_wmotr: dt={len(pads)-len(v097)}f pos={[round(x,1) for x in sj.pos]}", flush=True)

    # 6. 3f_wmotr_to_rr launchpad: v106 -> drop off WMotR ledge -> [-1488, 2253, 7217]
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(v106)
    for p in pads: g.step_game(p)
    clear_save_menu(g, sj, pads)
    walk_waypoints(g, sj, pads, [(1700, 5900, 180), (0, 6300, 220), (-1488, 7200, 120)], 15, 1, max_per_wp=110)
    jc.save_m64(os.path.join(OUT_ROOT, "_seed_3f_wmotr_to_rr.m64"), hdr_jp, pads)
    print(f"[6] _seed_3f_wmotr_to_rr: dt={len(pads)-len(v106)}f pos={[round(x,1) for x in sj.pos]}", flush=True)


if __name__ == "__main__":
    main()
