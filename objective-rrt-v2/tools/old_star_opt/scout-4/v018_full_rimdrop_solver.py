#!/usr/bin/env python3
"""End-to-end V018 BoB:S1 fast rim-drop solver on baserom.jp.z64!
Chains:
  1. v018_post_dlg17_prefix.m64 (jp=23467, -21f vs US!)
  2. Fast Throw #1 (rel=12 grab -> lands KBB at (1318.12, 4293.0, -5272.78) at rel=88, -21f vs US!)
  3. 1-Frame West-Rim Drop Throw #2 (backflip onto KBB at t=58 -> pushout to x=1298.1 -> 1f rim-drop!)
  4. 1-Frame West-Rim Drop Throw #3 (backflip onto KBB at t=58 -> pushout to x=1298.0 -> 1f rim-drop!)
  5. Dive to star spawn (1912, 4293, -4554) -> JP DIALOG_116 mash -> grounded star grab -> Save Menu -> L6A1!
"""
import math
import os
import re
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")

def get_kbb(st, pool, kbb_bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == kbb_bhv:
            return (
                C.read_i32(st.base, b + 332),     # oAction
                C.read_i32(st.base, b + 340),     # oTimer
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i16(st.base, b + 0xD4),
                C.read_u32(st.base, b + 0x130),
            )
    return None

def yaw_to_stick(target_yaw, cam_yaw, mag=127):
    rel = ((target_yaw - cam_yaw + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    sx = max(-128, min(127, int(round(mag * math.sin(rad)))))
    sy = max(-128, min(127, int(round(-mag * math.cos(rad)))))
    return sx, sy

def steer_to_point(st, tx, tz, max_mag=127, slow_dist=35.0):
    dx = tx - st.pos[0]
    dz = tz - st.pos[2]
    d = math.hypot(dx, dz)
    if d < 0.2:
        return GamePad(0, 0, 0)
    ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
    mag = max_mag if d > slow_dist else max(14, int(round(max_mag * d / slow_dist)))
    sx, sy = yaw_to_stick(ty, st.lakitu_yaw, mag)
    return GamePad(0, sx, sy)

def do_backflip_rimdrop(jp_gen, g, st, pool, kbb_bhv, snap_after_throw, throw_num, throw_yaw_aim=20):
    """From snap right after KBB is thrown (KBB a==4), execute a 1-frame west-rim drop for Throw #throw_num."""
    # 1. Measure exact KBB landing frame & coords
    C.restore_mutable(jp_gen, g, snap_after_throw)
    st.refresh_base()
    land_dt = None
    kx_l = kz_l = None
    for dt in range(40):
        g.step_game(GamePad(0, 0, 0))
        kb = get_kbb(st, pool, kbb_bhv)
        if kb and kb[0] == 6:
            land_dt = dt + 1
            kx_l, kz_l = kb[2], kb[4]
            break
    if land_dt is None:
        print(f"[Throw #{throw_num}] ERROR: KBB did not land!")
        return None
    print(f"\n[Throw #{throw_num}] KBB lands in {land_dt}f at ({kx_l:.2f}, {kz_l:.2f})")

    # 2. Route Mario to south staging point (~kx_l, kz_l + 355), dodging shockwave at land_dt,
    #    facing yaw~60, crouched and ready to backflip at t=26..28!
    #    Note: backflip lasts ~31f in the air (vy=62, g=4 -> 31f), moving ~-15.6u/f * 31f = ~480u max (or ~350u with slight forward stick).
    C.restore_mutable(jp_gen, g, snap_after_throw)
    st.refresh_base()
    pads = []
    # Wait out ACT_THROWING if in it, OR if in ACT_DIVE_SLIDE after rim-drop, roll out!
    # 2. Route Mario FAST to south staging zone (x~1325, z~kz_l + 350) via Jump -> Midair Dive -> Rollout over shockwave!
    #    Arrives ~t=12..16 -> 10+ frames early to turn to bf_yaw, crouch, and launch 31f backflip at EXACTLY t=27 -> lands t=58!
    stage_x = max(1360.0, kx_l + 42.0)
    stage_z = kz_l + 355.0
    jumped = False
    dove = False
    for step in range(95):
        kb = get_kbb(st, pool, kbb_bhv)
        dt = len(pads)
        if kb and kb[0] == 6 and kb[1] >= 12 and (st.action & 0x08000000) != 0 and st.fvel == 0.0 and st.pos[2] > kz_l + 300.0:
            break
        if kb and kb[0] == 6 and kb[1] >= 24:
            break
        if st.action == 0x80000589:
            p = GamePad(0, 0, 0)
        elif st.action == 0x00880456:
            p0 = steer_to_point(st, stage_x, stage_z, max_mag=127, slow_dist=10.0)
            p = GamePad(0x8000, p0.stick_x, p0.stick_y)
        elif not jumped and st.action == 0x04000440 and st.fvel >= 8.0 and st.pos[2] < kz_l + 40.0:
            p0 = steer_to_point(st, 1455.0, kz_l + 240.0, max_mag=127, slow_dist=10.0)
            p = GamePad(0x8000, p0.stick_x, p0.stick_y)
            jumped = True
        elif jumped and not dove and st.action == 0x03000880 and st.pos[1] > 4305.0:
            p0 = steer_to_point(st, 1455.0, kz_l + 240.0, max_mag=127, slow_dist=10.0)
            p = GamePad(0x4000, p0.stick_x, p0.stick_y)
            dove = True
        elif dt == land_dt - 4 and st.pos[1] < 4294.0:
            p0 = steer_to_point(st, stage_x, stage_z, max_mag=127, slow_dist=10.0)
            p = GamePad(0x8000, p0.stick_x, p0.stick_y)
        elif st.pos[2] < kz_l + 60.0:
            p = steer_to_point(st, 1455.0, kz_l + 240.0, max_mag=127, slow_dist=10.0)
        else:
            d_z = stage_z - st.pos[2]
            d_stop = (st.fvel * st.fvel) / 4.2 + 5.0
            if d_z > d_stop and (kb[0] != 6 or kb[1] < 19):
                p = steer_to_point(st, stage_x, stage_z, max_mag=127, slow_dist=30.0)
            else:
                p = GamePad(0, 0, 0)
        g.step_game(p); pads.append(p)

    # Ensure we reach stationary idle on ground
    for _ in range(10):
        if (st.action & 0x08000000) != 0 and st.fvel == 0.0:
            break
        g.step_game(GamePad(0, 0, 0)); pads.append(GamePad(0, 0, 0))

    kb = get_kbb(st, pool, kbb_bhv)
    print(f"  Staging IDLE at t={kb[1]}: M=({st.pos[0]:.1f},{st.pos[1]:.1f},{st.pos[2]:.1f}) fv={st.fvel:.1f} y={st.yaw} act={st.action:#x}")
    snap_stage = C.dump_mutable(jp_gen, g)

    # 3. Sweep (wait_i, turn to bf_yaw, 1f Z crouch, Z+A backflip, air_z <= 16 so landing fv stays <= -12!!)
    dx0 = st.pos[0] - (kx_l - 2.0)
    dz0 = st.pos[2] - (kz_l + 10.0)
    est_yaw = int(round(math.atan2(dx0, max(280.0, dz0)) * 32768.0 / math.pi))
    best_push = None
    debug_lands = []
    debug_pushes = []
    base_w = max(0, 21 - kb[1])
    for wait_i in range(base_w, base_w + 9):
        for bf_yaw in range(est_yaw - 2500, est_yaw + 2501, 150):
            for air_z in (-32, -16, -8, 0, 8, 16):
                C.restore_mutable(jp_gen, g, snap_stage)
                st.refresh_base()
                bp = []
                for _ in range(wait_i):
                    p = GamePad(0, 0, 0)
                    g.step_game(p); bp.append(p)
                # Turn cleanly to bf_yaw (up to 9 frames at 2048/f, mag=16 so fv stays low!)
                for _ in range(9):
                    if abs(((st.yaw - bf_yaw + 32768) % 65536) - 32768) < 200:
                        break
                    sx, sy = yaw_to_stick(bf_yaw, st.lakitu_yaw, 16)
                    p = GamePad(0, sx, sy); g.step_game(p); bp.append(p)
                # 1f Z crouch (0x0c008221)
                p = GamePad(0x2000, 0, 0); g.step_game(p); bp.append(p)
                # Backflip! (Z + A = 0xA000)
                p = GamePad(0xA000, 0, 0); g.step_game(p); bp.append(p)
                if st.action != 0x01000883:
                    continue
                landed_ok = False
                land_pt = None
                for af in range(38):
                    if air_z != 0:
                        wy = bf_yaw if air_z > 0 else ((bf_yaw + 32768 + 32768) % 65536) - 32768
                        sx, sy = yaw_to_stick(wy, st.lakitu_yaw, abs(air_z))
                    else:
                        sx, sy = 0, 0
                    p = GamePad(0, sx, sy)
                    g.step_game(p); bp.append(p)
                    if st.action != 0x01000883:
                        kb = get_kbb(st, pool, kbb_bhv)
                        d_kbb = math.hypot(st.pos[0] - (kx_l - 8.0), st.pos[2] - (kz_l - 5.0))
                        land_pt = (round(st.pos[0],1), round(st.pos[2],1), kb[0], kb[1])
                        if len(debug_lands) < 10 or d_kbb < debug_lands[-1][0]:
                            debug_lands.append((round(d_kbb,1), kb[0], kb[1], round(st.pos[0],1), round(st.pos[2],1), wait_i, bf_yaw, air_z))
                            debug_lands.sort()
                            debug_lands = debug_lands[:5]
                        if abs(st.pos[1] - 4293.0) < 1.0 and kb and (kb[0] == 2 or (kb[0] == 6 and kb[1] >= 56)):
                            landed_ok = True
                        break
                if not landed_ok:
                    continue
                # Step neutral frames through KBB a=2 (t>=2) pushout + ACT_BACKFLIP_LAND_STOP!
                pushed_to_rim = False
                for _ in range(22):
                    p = GamePad(0, 0, 0)
                    g.step_game(p); bp.append(p)
                    if st.pos[1] < 4292.5 or st.action == 0x20370:
                        break
                    kb = get_kbb(st, pool, kbb_bhv)
                    if kb and kb[0] == 2 and kb[1] >= 2 and abs(kb[5]) < 12000 and 1298.00 <= st.pos[0] <= 1299.00 and st.pos[2] < kz_l - 105.0 and st.pos[2] > kz_l - 210.0:
                        if st.fvel == 0.0:
                            pushed_to_rim = True
                            break
                if not pushed_to_rim and land_pt and math.hypot(land_pt[0] - (kx_l - 8.0), land_pt[1] - (kz_l - 5.0)) < 35.0 and len(debug_pushes) < 6:
                    kb = get_kbb(st, pool, kbb_bhv)
                    debug_pushes.append((land_pt, (round(st.pos[0],2), round(st.pos[1],1), round(st.pos[2],2), kb[0] if kb else -1, kb[5] if kb else 0, hex(st.action))))
                if pushed_to_rim:
                    kb = get_kbb(st, pool, kbb_bhv)
                    sc = len(bp) * 5.0 + abs(st.pos[0] - 1298.10) * 100.0 + abs(st.pos[2] - (kz_l - 150.0))
                    if best_push is None or sc < best_push[0]:
                        best_push = (sc, len(pads) + len(bp), round(st.pos[0], 3), round(st.pos[2], 2), kb[0], kb[1], bp, C.dump_mutable(jp_gen, g))

    if best_push is None:
        print(f"  [Throw #{throw_num}] ERROR: no backflip pushout to x=1298.1 found!")
        print(f"    Closest landings: {debug_lands[:5]}")
        print(f"    Sample pushes: {debug_pushes[:5]}")
        return None
    print(f"  [Throw #{throw_num}] PUSHOUT TO RIM! dt={best_push[1]} M=({best_push[2]}, {best_push[3]}) KBB=(a={best_push[4]} t={best_push[5]})")

    # 4. From pushout rim stop (x~1298.0..1298.5), walk +z -> punch (B) -> ACT_PICKING_UP (x <= 1298.0!) -> 1f rim-drop Throw!
    snap_rim = best_push[7]
    C.restore_mutable(jp_gen, g, snap_rim)
    st.refresh_base()
    print(f"    snap_rim: M=({st.pos[0]:.3f},{st.pos[1]:.1f},{st.pos[2]:.2f}) y={st.yaw} act={st.action:#x} KBB={get_kbb(st, pool, kbb_bhv)[:6]}")
    rim_debug = []
    for pre_w in (0, 1, 2):
        for walk_f in range(1, 11):
            for walk_mag in (36, 52, 72, 96, 127):
                for ty in (-300, -180, -100, -50, -20, 0, 10, 31, 60):
                    C.restore_mutable(jp_gen, g, snap_rim)
                    st.refresh_base()
                    rp = []
                    for _ in range(pre_w):
                        p = GamePad(0, 0, 0)
                        g.step_game(p); rp.append(p)
                    # Walk +z along rim
                    fell = False
                    for _ in range(walk_f):
                        sx, sy = yaw_to_stick(ty, st.lakitu_yaw, walk_mag)
                        p = GamePad(0, sx, sy)
                        g.step_game(p); rp.append(p)
                        if st.pos[1] < 4292.9 or st.action == 0x0100088c:
                            fell = True
                            break
                    if fell:
                        continue
                    # Punch (B, stick=0) for up to 8 frames until ACT_PICKING_UP (0x383)
                    grabbed = False
                    for k in range(8):
                        p = GamePad(0x4000, 0, 0)
                        g.step_game(p); rp.append(p)
                        if st.action == 0x00000383:
                            grabbed = True
                            break
                        if st.action not in (0x04000440, 0x00800457, 0x0c400201):
                            break
                    if not grabbed:
                        continue
                    x0_g = st.pos[0]
                    # Frame +1: ast=0 -> ast=1 (KBB a=1, KBB pushout shifts Mario to x <= 1298.0!)
                    p1 = GamePad(0, 0, 0)
                    g.step_game(p1); rp.append(p1)
                    x1_g = st.pos[0]
                    # Frame +2: INPUT_OFF_FLOOR drops KBB (KBB a=4!) + B + stick -> ACT_DIVE_SLIDE!
                    sx, sy = yaw_to_stick(max(0, ty), st.lakitu_yaw, 127)
                    p2 = GamePad(0x4000, sx, sy)
                    g.step_game(p2); rp.append(p2)
                    kb2 = get_kbb(st, pool, kbb_bhv)
                    if len(rim_debug) < 5:
                        rim_debug.append((round(x0_g,3), round(x1_g,3), round(st.pos[0],3), kb2[0] if kb2 else -1, hex(st.action), ty, walk_f, walk_mag))
                    if kb2 and kb2[0] == 4 and st.pos[1] >= 4292.5:
                        # Verify KBB stays on summit (lands at y=4293, a=6 or a=7)!
                        snap_out = C.dump_mutable(jp_gen, g)
                        land_ok = False
                        for _ in range(35):
                            g.step_game(GamePad(0, 0, 0))
                            kbl = get_kbb(st, pool, kbb_bhv)
                            if kbl and kbl[0] in (6, 7) and abs(kbl[3] - 4293.0) < 5.0:
                                land_ok = True
                                break
                            if kbl and kbl[0] == 5:
                                break
                        if not land_ok:
                            continue
                        C.restore_mutable(jp_gen, g, snap_out)
                        st.refresh_base()
                        all_pads = pads + best_push[6] + rp
                        print(f"  *** [Throw #{throw_num}] 1-FRAME RIM-DROP SUCCESS! dt={len(all_pads)} M=({st.pos[0]:.2f},{st.pos[1]:.1f},{st.pos[2]:.2f}) act={st.action:#x} KBB=(a=4 y={kb2[5]})")
                        return all_pads, snap_out

    print(f"  [Throw #{throw_num}] ERROR: pushout succeeded but 1-frame rim-drop did not trigger! rim_debug={rim_debug}")
    return None

def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    jp_hdr, pre_pads = C.load_m64(PREFIX_M64)
    g = jp_gen.create_game()
    for p in pre_pads:
        g.step_game(p)
    st = C.FastState(g, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # === THROW #1 (rel=12 grab -> rel=64 throw -> rel=88 land at (1318.12, -5272.78)) ===
    t1_pads = []
    sx, sy = yaw_to_stick(-20000, st.lakitu_yaw)
    g.step_game(GamePad(0, sx, sy)); t1_pads.append(GamePad(0, sx, sy))
    for _ in range(7):
        sx, sy = yaw_to_stick(-4500, st.lakitu_yaw)
        p = GamePad(0, sx, sy); g.step_game(p); t1_pads.append(p)
    for k in range(6):
        p = GamePad(0x4000 if k == 0 else 0, 0, 0)
        g.step_game(p); t1_pads.append(p)
        if st.action == 0x00000383:
            break
    while True:
        p = GamePad(0x4000, 0, 0) if st.action == 0x08000208 else GamePad(0, 0, 0)
        g.step_game(p); t1_pads.append(p)
        kb = get_kbb(st, pool, kbb_jp)
        if kb and kb[0] == 4:
            break
    print(f"[Throw #1] Thrown at rel={len(t1_pads)} (US=64 -> {len(t1_pads)-64:+d}f, total_delta={len(t1_pads)-64-21:+d}f)")
    snap_t1 = C.dump_mutable(jp_gen, g)

    # === THROW #2 ===
    res2 = do_backflip_rimdrop(jp_gen, g, st, pool, kbb_jp, snap_t1, 2, throw_yaw_aim=31)
    if res2 is None:
        return
    t2_pads, snap_t2 = res2
    rel2 = len(t1_pads) + len(t2_pads)
    print(f"[Throw #2] Total rel={rel2} (US=159 -> {rel2-159:+d}f, total_delta={rel2-159-21:+d}f)")

    # === THROW #3 ===
    res3 = do_backflip_rimdrop(jp_gen, g, st, pool, kbb_jp, snap_t2, 3, throw_yaw_aim=10)
    if res3 is None:
        return
    t3_pads, snap_t3 = res3
    rel3 = rel2 + len(t3_pads)
    print(f"[Throw #3] Total rel={rel3} (US=254 -> {rel3-254:+d}f, total_delta={rel3-254-21:+d}f)")

    # === POST-THROW #3 -> DIVE TO STAR SPAWN (1912, -4554) -> JP DIALOG_116 -> STAR GRAB -> L6A1 ===
    C.restore_mutable(jp_gen, g, snap_t3)
    st.refresh_base()
    t4_pads = []
    prev_btn = t3_pads[-1].button
    # First get to star landing spot (1915, -4552) while KBB flies & lands (a==7) & triggers DIALOG_116!
    star_bhv = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvStar"', txt_jp).group(1).replace("_", ""), 16)
    def get_star():
        for i in range(240):
            b = pool + i * 0x260
            if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == star_bhv:
                return (
                    C.read_f32(st.base, b + 0xA0),
                    C.read_f32(st.base, b + 0xA4),
                    C.read_f32(st.base, b + 0xA8),
                    C.read_i32(st.base, b + 0x138), # oIntangibleTimer
                    C.read_i32(st.base, b + 332),
                )
        return None

    for f in range(450):
        if st.stars == 21 and st.level == 6 and st.area == 1:
            break
        if st.in_blocking_dialog() or st.action == 0x20001306:
            p = C.dialog_mash_pad(st, prev_btn)
        elif st.in_save_menu() or st.action == 0x00001302 or st.stars == 21:
            p = C.save_menu_mash_pad(st, prev_btn)
        else:
            star = get_star()
            if star is not None:
                sx_t, sy_t, sz_t, intang, sact = star
                d2d = math.hypot(st.pos[0] - sx_t, st.pos[2] - sz_t)
                if d2d > 18.0:
                    p = steer_to_point(st, sx_t, sz_t, max_mag=127, slow_dist=30.0)
                elif sy_t > st.pos[1] + 25.0 and sy_t < st.pos[1] + 150.0 and st.pos[1] < 4294.0:
                    # Jump toward star!
                    p = steer_to_point(st, sx_t, sz_t, max_mag=60, slow_dist=20.0)
                    p = GamePad(0x8000, p.stick_x, p.stick_y)
                elif st.action == 0x03000880 and st.pos[1] > 4330.0:
                    # Ground pound into star for grounded dance!
                    p = GamePad(0x2000, 0, 0)
                else:
                    p = steer_to_point(st, sx_t, sz_t, max_mag=60, slow_dist=20.0)
            else:
                # Race to (1918, -4552) before DIALOG_116 triggers!
                if st.action == 0x00880456:
                    p0 = steer_to_point(st, 1918.0, -4552.0, max_mag=127, slow_dist=20.0)
                    p = GamePad(0x8000, p0.stick_x, p0.stick_y)
                else:
                    p = steer_to_point(st, 1918.0, -4552.0, max_mag=127, slow_dist=40.0)
                    if st.action == 0x04000440 and st.fvel >= 29.0 and math.hypot(st.pos[0]-1918.0, st.pos[2]-(-4552.0)) > 150.0:
                        p = GamePad(0x4000, p.stick_x, p.stick_y)
        g.step_game(p); t4_pads.append(p); prev_btn = p.button

    all_jp = list(pre_pads) + t1_pads + t2_pads + t3_pads + t4_pads
    tot = len(all_jp)
    dur = tot - 22807
    vdelta = dur - 1295
    print(f"\n=== END RESULT ===")
    print(f"L{st.level}A{st.area} stars={st.stars} act={st.action:#x} pos={[round(x,1) for x in st.pos]} rng={st.rng:#06x}")
    print(f"total_jp={tot} dur={dur} (US=1295 -> visit_delta={vdelta:+d}f!! SAVED {24924-tot:+d}f vs old v018.m64!)")
    if st.stars == 21 and st.level == 6 and st.area == 1:
        out_p = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_rimdrop_raw.m64")
        C.save_m64(out_p, jp_hdr, all_jp)
        print(f"SAVED: {out_p}")

if __name__ == "__main__":
    main()
