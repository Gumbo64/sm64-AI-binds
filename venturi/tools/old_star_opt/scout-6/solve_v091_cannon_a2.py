#!/usr/bin/env python3
"""Build v091_a2_66c_ckpt.m64 (L11A2 entry with c>=66, exact chain/v090.m64 prefix!) via:
  1. From v091_highc_ckpt.m64[:141401] (c=57 in L11A1):
       TELE_RIM (s=92 -> s=91 (-2865, 3328, 3065)) -> BOX55 (-3760, 700, 4120) (+10c box -> c=66!).
  2. TELE_RIM back up to (-2865, 3328, 3065) -> walk east to Bob-omb Buddy s=1 (-2, 3200, 3583) -> open WDW Cannon (course_stars[10] & 0x80)!
  3. Walk back to Cannon s=15 (-2688, 3328, 3198) -> enter ACT_IN_CANNON -> 2D aim sweep -> shoot directly into NE Downtown Enclosure (x in [3600..4580], z in [-3820..-2830])!
  4. Drop/swim down the vertical shaft (4100, -1100, -3327) and swim west to SURFACE_INSTANT_WARP_1C (350, -1100, -3327) -> L11A2 with c>=66!
  5. Save tools/old_star_opt/scout-6/v091_a2_66c_ckpt.m64!
"""
import math
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def slot_alive(sj, slot):
    oa = sj.A["gObjectPool"] + slot * 0x260
    flags = jc.read_u16(sj.base, oa + 0x74)
    act = jc.read_u32(sj.base, oa + 0x14C)
    return bool(flags & 1) and act == 2


def scan_coins_a1(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    yc = []
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        it = jc.read_u32(sj.base, oa + 0x130)
        if it == 0x10:
            ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
            oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
            oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
            yc.append((math.dist((mx, my, mz), (ox, oy, oz)), (ox, oy, oz), i))
    yc.sort(key=lambda t: t[0])
    return yc


def run_macro(gj, sj, tgt, kind, n_f=8):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        act = sj.action
        if (act & 0x00002000) != 0 and act not in (0x04000440, 0x04000470, 0x04000471):
            tgt_yaw = math.atan2(dx, dz)
            myaw = (sj.yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
            dyaw = math.atan2(math.sin(tgt_yaw - myaw), math.cos(tgt_yaw - myaw))
            sx = clamp_s(-dyaw * 160.0)
            sy = clamp_s(-dy * 0.45)
            btn = 0x8000 if (k in (0, 3, 6)) else 0
            if kind in ("jump", "sideflip", "backflip"): sy = -127; btn = 0x8000 if k < 4 else 0
            elif kind in ("dive", "longjump"): sy = 127; btn = 0x8000 if (k in (0, 2, 4, 6)) else 0
            elif kind == "run_l40": sx = -127
            elif kind == "run_r40": sx = 127
            p = GamePad(btn, sx, sy)
        else:
            ang = math.atan2(dx, dz)
            btn = 0
            if kind == "run": pass
            elif kind == "run_l40": ang += 0.7
            elif kind == "run_r40": ang -= 0.7
            elif kind == "run_l85": ang += 1.48
            elif kind == "run_r85": ang -= 1.48
            elif kind == "jump":
                if k < 4: btn = 0x8000
            elif kind == "jump_l45":
                ang += 0.78
                if k < 4: btn = 0x8000
            elif kind == "jump_r45":
                ang -= 0.78
                if k < 4: btn = 0x8000
            elif kind == "longjump":
                if k == 0: btn = 0x2000
                elif k in (1, 2): btn = 0xA000
            elif kind == "dive":
                if k == 0: btn = 0x4000
                elif k == 4: btn = 0x8000
            elif kind == "sideflip":
                if k < 2: ang += math.pi
                elif k < 6: btn = 0x8000
            elif kind == "wallkick":
                if k in (0, 2, 4, 6): btn = 0x8000
            elif kind == "backflip":
                if k == 0: btn = 0x2000
                elif k < 5: btn = 0xA000
                ang += math.pi
            elif kind == "talk":
                if k in (0, 2, 4): btn = 0x4000
            sx, sy = stick_for_angle(sj, ang, 127.0)
            p = GamePad(btn, sx, sy)
        gj.step_game(p); pads.append(p)
    return pads


def main():
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, highc = jc.load_m64(str(OUT_TOOLS / "v091_highc_ckpt.m64"))

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    macros = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "wallkick", "backflip", "talk"]

    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, max_steps=65, step_f=8, beam_w=24, area_req=1, label="b"):
        jc.restore_mutable(jg, gj, cur_snap)
        beam = [(score_fn(sj), cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                tgt = tgt_fn(sj)
                for mk in macros:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt, mk, n_f=step_f)
                    if sj.level != 11 or (area_req is not None and sj.area != area_req): continue
                    if done_fn(sj):
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f)! lv={sj.level}.{sj.area} c={sj.coins} act={sj.action:#x} pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0]//180), int(sj.pos[1]//160), int(sj.pos[2]//180), sj.coins)
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= beam_w: break
            if not beam: break
            if (step + 1) % 15 == 0:
                jc.restore_mutable(jg, gj, beam[0][1])
                print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) c={sj.coins} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)
        return None, None

    rim_ckpt = OUT_TOOLS / "v091_a1_66c_rim_ckpt.m64"
    if rim_ckpt.exists():
        _, ck = jc.load_m64(str(rim_ckpt))
        for p in ck: gj.step_game(p)
        snap_cur = jc.dump_mutable(jg, gj); all_pads = list(ck)
        print(f"Loaded v091_a1_66c_rim_ckpt: len={len(all_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    else:
        j_cut = 141401
        for idx in range(j_cut): gj.step_game(highc[idx])
        snap_cur = jc.dump_mutable(jg, gj); all_pads = list(highc[:j_cut])
        print(f"Start L11A1 j={j_cut}: c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

        # 1. Teleport s=92 -> s=91 (-2865, 3328, 3065)!
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st: (818.0, 0.0, 3634.0),
            score_fn=lambda st: (-20000.0 if (st.pos[0] < -2000.0 and st.pos[1] > 3000.0 and st.pos[2] > 2500.0) else 0.0) + math.dist(st.pos, (818.0, 0.0, 3634.0)),
            done_fn=lambda st: st.pos[0] < -2000.0 and st.pos[1] > 3000.0 and st.pos[2] > 2500.0,
            max_steps=65, step_f=8, beam_w=24, label="TELE_RIM_1",
        )
        assert sn_n is not None
        snap_cur = sn_n; all_pads.extend(ps_n)

        # 2. Drop onto BOX55 (-3760, 700, 4120) -> break -> wait 18f -> sweep to c>=66!
        BOX55 = (-3760.0, 700.0, 4120.0)
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st: BOX55,
            score_fn=lambda st: (-8000.0 if not slot_alive(st, 55) else 0.0) - 500.0 * st.coins + math.sqrt((st.pos[0]-BOX55[0])**2 + 0.5*(st.pos[1]-BOX55[1])**2 + (st.pos[2]-BOX55[2])**2),
            done_fn=lambda st: not slot_alive(st, 55),
            max_steps=55, step_f=8, beam_w=24, label="BOX55",
        )
        assert sn_n is not None
        snap_cur = sn_n; all_pads.extend(ps_n)
        jc.restore_mutable(jg, gj, snap_cur)
        for _ in range(18):
            p0 = GamePad(0, 0, 0); gj.step_game(p0); all_pads.append(p0)
        snap_cur = jc.dump_mutable(jg, gj)
        for _ in range(10):
            jc.restore_mutable(jg, gj, snap_cur)
            if sj.coins >= 66: break
            yc = [c for c in scan_coins_a1(sj) if c[0] < 1200.0]
            if not yc: break
            cb = sj.coins
            sn_c, ps_c = beam_to(
                snap_cur,
                tgt_fn=lambda st, p0=yc[0][1]: p0,
                score_fn=lambda st, p0=yc[0][1]: -2000.0 * st.coins + math.dist(st.pos, p0),
                done_fn=lambda st, c0=cb: st.coins > c0,
                max_steps=20, step_f=6, beam_w=20, label=f"B55_C{cb}",
            )
            if sn_c is None: break
            snap_cur = sn_c; all_pads.extend(ps_c)

        # 3. Teleport s=92 (818, 0, 3634) -> s=91 (-2865, 3328, 3065) again!
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st: (818.0, 0.0, 3634.0),
            score_fn=lambda st: (-20000.0 if (st.pos[0] < -2000.0 and st.pos[1] > 3000.0 and st.pos[2] > 2500.0) else 0.0) + math.dist(st.pos, (818.0, 0.0, 3634.0)),
            done_fn=lambda st: st.pos[0] < -2000.0 and st.pos[1] > 3000.0 and st.pos[2] > 2500.0,
            max_steps=80, step_f=8, beam_w=24, label="TELE_RIM_2",
        )
        assert sn_n is not None
        snap_cur = sn_n; all_pads.extend(ps_n)
        jc.save_m64(str(rim_ckpt), hdr90, all_pads)
        print(f"Saved v091_a1_66c_rim_ckpt.m64! len={len(all_pads)} c={sj.coins}", flush=True)

    # 4. Walk/jump east along south rim to Bob-omb Buddy s=1 (-2, 3200, 3583) and talk to open cannon!
    BUDDY = (-2.0, 3200.0, 3583.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: BUDDY,
        score_fn=lambda st: (-30000.0 if st.action == 0x20001305 else 0.0) + math.sqrt((st.pos[0]-BUDDY[0])**2 + 2.0*(st.pos[1]-BUDDY[1])**2 + (st.pos[2]-BUDDY[2])**2),
        done_fn=lambda st: st.action == 0x20001305 or bool(st.course_stars[10] & 0x80),
        max_steps=85, step_f=8, beam_w=28, label="TALK_BUDDY",
    )
    assert sn_n is not None, "Could not reach/talk to Bob-omb Buddy s=1!"
    snap_cur = sn_n; all_pads.extend(ps_n)
    # Mash A to finish Bob-omb Buddy cannon-open cutscene!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(300):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if (sj.course_stars[10] & 0x80) and sj.action not in (0x20001305, 0x00001300, 0x00001306):
            break
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"WDW Cannon opened! wdw={sj.course_stars[10]:#04x} act={sj.action:#x} pos={tuple(round(x) for x in sj.pos)}", flush=True)
    assert sj.course_stars[10] & 0x80, "Cannon did not open!"

    # 5. Walk back to Cannon s=15 (-2688, 3328, 3198) (or drop & TELE_RIM s=92->s=91!) and enter ACT_IN_CANNON (0x00001320)!
    CANNON = (-2688.0, 3328.0, 3198.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: CANNON if st.pos[1] > 2800.0 else (818.0, 0.0, 3634.0),
        score_fn=lambda st: (-30000.0 if st.action == 0x00001320 else 0.0) + (math.dist(st.pos, CANNON) if st.pos[1] > 2800.0 else math.dist(st.pos, (818.0, 0.0, 3634.0)) + 4000.0),
        done_fn=lambda st: st.action == 0x00001320,
        max_steps=110, step_f=8, beam_w=28, label="ENTER_CANNON",
    )
    assert sn_n is not None, "Could not enter WDW Cannon!"
    snap_cur = sn_n; all_pads.extend(ps_n)
    # Wait 35 frames for cannon lid animation to finish and enter aiming state!
    jc.restore_mutable(jg, gj, snap_cur)
    for _ in range(40):
        p0 = GamePad(0, 0, 0); gj.step_game(p0); all_pads.append(p0)
    sn_aim = jc.dump_mutable(jg, gj)
    print(f"In Cannon aiming! pos={tuple(round(x) for x in sj.pos)} yaw={sj.yaw} act={sj.action:#x}", flush=True)

    # 6. 2D Cannon aim sweep -> shoot directly into NE Downtown Enclosure (x in [3600..4580], z in [-3820..-2830])!
    hit_shot = None
    # From (-2688, 3328, 3198) to (4100, 3072, -3327): dx=+6788, dz=-6525 -> sweep yaw_t and pitch_t!
    for sx_dir in (-127, 127):
        for t_yaw in range(0, 72, 3):
            for sy_dir in (127, -127):
                for t_pitch in (0, 6, 12, 18, 24, 32):
                    jc.restore_mutable(jg, gj, sn_aim)
                    sp = []
                    for k in range(max(t_yaw, t_pitch)):
                        sx = sx_dir if k < t_yaw else 0
                        sy = sy_dir if k < t_pitch else 0
                        p = GamePad(0, sx, sy); gj.step_game(p); sp.append(p)
                    # Fire A!
                    p_f = GamePad(0x8000, 0, 0); gj.step_game(p_f); sp.append(p_f)
                    for fl in range(110):
                        p0 = GamePad(0, 0, 0); gj.step_game(p0); sp.append(p0)
                        if sj.level != 11: break
                        if 3600.0 < sj.pos[0] < 4580.0 and -3820.0 < sj.pos[2] < -2830.0 and sj.pos[1] < 2900.0:
                            hit_shot = (jc.dump_mutable(jg, gj), sp)
                            print(f"  [CANNON BULLSEYE!!] sx={sx_dir} ty={t_yaw} sy={sy_dir} tp={t_pitch} fl={fl} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)
                            break
                    if hit_shot is not None: break
                if hit_shot is not None: break
            if hit_shot is not None: break
        if hit_shot is not None: break
    assert hit_shot is not None, "Cannon sweep missed NE Downtown Enclosure!"
    snap_cur, ps_shot = hit_shot; all_pads.extend(ps_shot)

    # 7. Inside NE Downtown Enclosure, drop/swim down to y=-1100 and west to SURFACE_INSTANT_WARP_1C (350, -1100, -3327) -> L11A2!
    jc.restore_mutable(jg, gj, snap_cur)
    if sj.area != 2:
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st: (4100.0, -1100.0, -3327.0) if st.pos[1] > -700.0 else (350.0, -1100.0, -3327.0),
            score_fn=lambda st: (-30000.0 if st.area == 2 else 0.0) + (math.dist(st.pos, (4100.0, -1100.0, -3327.0)) + 4000.0 if st.pos[1] > -700.0 else math.dist(st.pos, (350.0, -1100.0, -3327.0))),
            done_fn=lambda st: st.area == 2,
            max_steps=110, step_f=8, beam_w=24, area_req=None, label="TUNNEL_WARP",
        )
        assert sn_n is not None, "Could not swim through Downtown instant warp!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    jc.restore_mutable(jg, gj, snap_cur)
    print(f"ARRIVED IN L11A2 WITH c={sj.coins}!! len={len(all_pads)} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)
    jc.save_m64(str(OUT_TOOLS / "v091_a2_66c_ckpt.m64"), hdr90, all_pads)
    print("Saved v091_a2_66c_ckpt.m64!", flush=True)


if __name__ == "__main__":
    main()
