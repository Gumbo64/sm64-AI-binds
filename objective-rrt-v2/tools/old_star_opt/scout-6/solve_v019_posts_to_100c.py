#!/usr/bin/env python3
"""From v019_73c_won.m64 (27,397f, +2473f, 73c, ep_status=1 won=1 locked):
1. Pop all 4 Wooden Posts on the plateau (26 -> 25 -> 27 -> 28) -> ~93c!
2. Run to Post #5 (260, 768, 1920) + Red Coin #49 (250, 1000, 1920) -> 100c!
3. Immediately collect the spawned BoB:100c star -> 22★ (bob_cs=0x61, ep_status=1)!
4. Save v019_22s_100c_won.m64 ready for 45s KoopaRace::Claim -> 23★ @ 6.1 + V022 S5!
"""
import math
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"


def main():
    jp_hdr, jp_pads = jc.load_m64(str(OUT_TOOLS / "v019_73c_won.m64"))
    jp_pads = list(jp_pads)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in jp_pads:
        g.step_game(p)

    def steer_toward(world_ang, btn=0, mag=127):
        cam = jc.read_i16(sj.base, sj.A["gLakituState"] + jc.LAKITU_yaw)
        rel = ((world_ang - (cam + 32768) + 32768) % 65536) - 32768
        rad = rel * (2.0 * math.pi / 65536.0)
        return GamePad(
            btn,
            max(-127, min(127, int(round(-mag * math.sin(rad))))),
            max(-127, min(127, int(round(mag * math.cos(rad))))),
        )

    def yaw_to(tx, tz):
        return int(round(math.atan2(tx - sj.pos[0], tz - sj.pos[2]) * 32768.0 / math.pi))

    def step(p):
        g.step_game(p)
        jp_pads.append(p)

    def active_yellow_near(px, pz, rad=550, min_y=300):
        res = []
        for o in jc.scan_jp_objects(sj):
            if o["interact_type"] == 16 and o["bhv"] != 0x7f8a90:
                if math.hypot(o["pos"][0] - px, o["pos"][2] - pz) < rad and o["pos"][1] > min_y:
                    res.append(o)
        return res

    def grab_post_coins(px, pz, target_c, max_f=150):
        for f in range(max_f):
            if sj.coins >= target_c or sj.coins >= 100:
                break
            objs = active_yellow_near(px, pz, rad=950)
            if not objs:
                if f > 25:
                    break
                step(GamePad(0, 0, 0))
                continue
            objs.sort(key=lambda o: math.hypot(o["pos"][0] - sj.pos[0], o["pos"][2] - sj.pos[2]))
            o = objs[0]
            d_m = math.hypot(o["pos"][0] - sj.pos[0], o["pos"][2] - sj.pos[2])
            btn = 0x8000 if (d_m < 140 and o["pos"][1] > sj.pos[1] + 50) else 0
            step(steer_toward(yaw_to(o["pos"][0], o["pos"][2]), btn=btn))

    def circle_post(px, pz, slot, max_f=190):
        c0 = sj.coins
        f_start = len(jp_pads)
        pop_f = -1
        for f in range(max_f):
            if sj.coins >= 100:
                break
            dx, dz = sj.pos[0] - px, sj.pos[2] - pz
            r = math.hypot(dx, dz)
            ang_out = math.atan2(dx, dz)
            rad_corr = max(-1.1, min(1.1, (r - 85.0) / 65.0))
            move_rad = ang_out + math.pi / 2 + rad_corr
            step(steer_toward(int(round(move_rad * 32768.0 / math.pi))))
            if f > 25 and f % 2 == 0:
                if len(active_yellow_near(px, pz, rad=450)) >= 3 or sj.coins >= c0 + 3:
                    pop_f = f
                    break
        grab_post_coins(px, pz, c0 + 5, max_f=130)
        print(f"  Post slot={slot} ({px},{pz}): pop_f={pop_f:3d} dur={len(jp_pads)-f_start:3d}f coins={c0}->{sj.coins} (+{sj.coins-c0}) f={len(jp_pads)} (+{len(jp_pads)-24924}f)", flush=True)

    def run_to(tx, tz, tol=110, max_f=180, jump_ok=True):
        for f in range(max_f):
            if sj.coins >= 100:
                break
            if math.hypot(sj.pos[0] - tx, sj.pos[2] - tz) < tol:
                break
            btn = 0
            if jump_ok:
                if f % 26 == 2 and sj.fvel > 28 and sj.action == 0x04000440:
                    btn = 0x4000
                elif f % 26 == 14:
                    btn = 0x8000
            step(steer_toward(yaw_to(tx, tz), btn=btn))

    print(f"Start: f={len(jp_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    # 1. Pop all 4 plateau posts (26 -> 25 -> 27 -> 28) & sweep leftover coins!
    run_to(-5500, 1710, tol=100, max_f=60)
    circle_post(-5500, 1800, 26)
    run_to(-6410, 1800, tol=100, max_f=70)
    circle_post(-6500, 1800, 25)
    run_to(-6500, 2910, tol=100, max_f=70)
    circle_post(-6500, 3000, 27)
    run_to(-5590, 3000, tol=100, max_f=70)
    circle_post(-5500, 3000, 28)
    # Grab any remaining loose coins on the plateau!
    grab_post_coins(-6000, 2400, 95, max_f=80)
    jc.save_m64(str(OUT_TOOLS / "v019_plateau_93c_won.m64"), jp_hdr, jp_pads)
    print(f"Saved v019_plateau_93c_won.m64: f={len(jp_pads)} (+{len(jp_pads)-24924}f) c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # 2. Go AROUND the fence via south bridge (-4200, 4200) -> (-2200, 4200) -> (-800, 3200) -> (260, 1920) to Post #5 + Red Coin #49!
    if sj.coins < 100:
        for wx, wz in [(-4600, 3800), (-3400, 4400), (-2000, 4400), (-800, 3600), (180, 2500), (180, 1920)]:
            run_to(wx, wz, tol=180, max_f=110)
        print(f"  Reached Post #5 area: f={len(jp_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
        circle_post(260, 1920, 131)

    # 3. Grab Red Coin #49 (250, 1000, 1920) + Red Coin #50 (1600, 980, 4440) if needed!
    if sj.coins < 100:
        for f in range(90):
            if sj.coins >= 100: break
            d = math.hypot(sj.pos[0] - 250, sj.pos[2] - 1920)
            btn = 0x8000 if (d < 180 and f % 14 < 5) else 0
            step(steer_toward(yaw_to(250, 1920), btn=btn))
        print(f"  After Red Coin #49 jump: f={len(jp_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    if sj.coins < 100:
        for wx, wz in [(700, 3000), (1200, 3800), (1600, 4440)]:
            run_to(wx, wz, tol=90, max_f=140)
        for f in range(80):
            if sj.coins >= 100: break
            btn = 0x8000 if (f % 16 < 6) else 0
            step(steer_toward(yaw_to(1600, 4440), btn=btn))
        print(f"  After Red Coin #50: f={len(jp_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # 4. Once coins >= 100, collect the spawned 100c star (22★) and wait out the no-exit star dance!
    if sj.coins >= 100:
        print(f"*** HIT {sj.coins} COINS at f={len(jp_pads)} (+{len(jp_pads)-24924}f)! Grabbing 100c star... ***", flush=True)
        for f in range(260):
            # Find spawned 100c star
            stars = [o for o in jc.scan_jp_objects(sj) if o["bhv"] in jc.JP_STAR_BEHAVIORS]
            if sj.stars >= 22 and sj.action not in (0x00001307, 0x00001302, 0x20001305) and sj.dialog == -1:
                break
            if sj.stars >= 22:
                # Mash A through star dance / dialog
                step(GamePad(0x8000 if (f % 2 == 0) else 0, 0, 0))
            elif stars:
                st_obj = min(stars, key=lambda o: math.hypot(o["pos"][0] - sj.pos[0], o["pos"][2] - sj.pos[2]))
                d = math.hypot(st_obj["pos"][0] - sj.pos[0], st_obj["pos"][2] - sj.pos[2])
                btn = 0x8000 if (d < 160 and st_obj["pos"][1] > sj.pos[1] + 40 and f % 14 < 6) else 0
                step(steer_toward(yaw_to(st_obj["pos"][0], st_obj["pos"][2]), btn=btn))
            else:
                step(GamePad(0, 0, 0))

    ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
    k_act = jc.read_i32(sj.base, sj.A["gObjectPool"] + 113 * jc.OBJECT_SIZE + jc.OBJ_oAction)
    out_p = OUT_TOOLS / "v019_22s_100c_won.m64"
    jc.save_m64(str(out_p), jp_hdr, jp_pads)
    print(f"\nSAVED {out_p.name}: len={len(jp_pads)} (+{len(jp_pads)-24924}f) lv={sj.level}.{sj.area} stars={sj.stars} c={sj.coins} bob_cs={sj.course_stars[0]:#04x} ep={ep} k_act={k_act} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)


if __name__ == "__main__":
    main()
