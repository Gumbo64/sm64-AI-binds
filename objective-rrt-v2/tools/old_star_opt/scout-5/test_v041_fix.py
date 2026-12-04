#!/usr/bin/env python3
"""Test fixing the 0.0156u drift at rel=1295 (or rel=1481) on V041 HMC:100c+S2!"""
import ctypes, json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def wu16(b, a, v): ctypes.c_uint16.from_address(b + a).value = v & 0xFFFF
def wu32(b, a, v): ctypes.c_uint32.from_address(b + a).value = v & 0xFFFFFFFF


def save_snapshot(game):
    ro = game.read_only
    total = game.memory.data_len(game.store)
    base = int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)
    stack_len = ro.start if ro.stop > ro.start else 0
    heap_start = ro.stop if ro.stop > ro.start else 0
    stack = ctypes.string_at(base, stack_len) if stack_len > 0 else b""
    heap = ctypes.string_at(base + heap_start, total - heap_start)
    return (stack, heap, heap_start)


def load_snapshot(game, snap):
    stack, heap, heap_start = snap
    base = int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)
    if stack: ctypes.memmove(base, stack, len(stack))
    if heap: ctypes.memmove(base + heap_start, heap, len(heap))


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    v41 = json.load(open(C.ROUTE_JSON))["visits"][41]
    _, pads42 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v042.m64"))

    u_lvl7, u_sync = 55038, 55083
    j_lvl7, j_sync = 75469, 75513

    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:u_lvl7]: gu.step_game(p)
    ur, ug = su.rng, su.gt
    for p in us_pads[u_lvl7:u_sync]: gu.step_game(p)
    us_ss0 = save_snapshot(gu)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads42[:j_lvl7]: gj.step_game(p)
    jp_pre_ss = save_snapshot(gj)

    # First check: compare MarioState & area/camera at rel=1294 & rel=1295
    load_snapshot(gj, jp_pre_ss)
    wu16(sj.base, C.JP["gRandomSeed16"], ur)
    wu32(sj.base, C.JP["gGlobalTimer"], ug + 1)
    for p in pads42[j_lvl7:j_sync]: gj.step_game(p)

    sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < u_sync + 1294:
        sess.step_once()
    # Save snapshot at rel=1294!
    us_1294 = save_snapshot(gu)
    jp_1294 = save_snapshot(gj)
    print(f"At rel=1294: dist={su.pos_dist(sj):.6f} U_c={su.coins} J_c={sj.coins} U_rng=0x{su.rng:04x} J_rng=0x{sj.rng:04x}", flush=True)

    # Check if Mario's faceAngle / slideYaw / forwardVel / camera yaw differ at rel=1294!
    for name, off, fmt in [("faceYaw", 0x26, "h"), ("slideYaw", 0x36, "h"), ("fv", 0x54, "f"), ("svx", 0x58, "f"), ("svz", 0x5C, "f")]:
        import struct
        vu = struct.unpack_from(fmt, ctypes.string_at(su.base + C.US["gMarioStates"] + off, 4))[0]
        vj = struct.unpack_from(fmt, ctypes.string_at(sj.base + C.JP["gMarioStates"] + off, 4))[0]
        print(f"  {name:10s}: U={vu} J={vj}", flush=True)

    # Check what happens if we nudge stick at rel=1294 (the frame BEFORE rel=1295!) or rel=1295!
    best = None
    for dx in range(-4, 5):
        for dy in range(-4, 5):
            load_snapshot(gu, us_1294); load_snapshot(gj, jp_1294)
            u_pad = us_pads[u_sync + 1294]
            gu.step_game(u_pad)
            gj.step_game(GamePad(u_pad.button, max(-127, min(127, u_pad.stick_x + dx)), max(-127, min(127, u_pad.stick_y + dy))))
            d1 = su.pos_dist(sj)
            if best is None or d1 < best[0]:
                best = (d1, dx, dy)
    print(f"Best 1-frame nudge on rel=1294->1295: dist={best[0]:.6f} dx={best[1]} dy={best[2]}", flush=True)

    # Now test full V041 run with that nudge on rel=1294 (and also scan nudges on rel=1294..1314 to grab coin 72 AND rel=1480 to hit SlideKick!)
    for label, set_r, set_g in [
        ("exact_rng+exact_gt", ur, ug + 1),
        ("exact_rng+jp_gt", ur, None),
        ("raw_jp", None, None),
    ]:
        load_snapshot(gu, us_ss0)
        load_snapshot(gj, jp_pre_ss)
        if set_r is not None: wu16(sj.base, C.JP["gRandomSeed16"], set_r)
        if set_g is not None: wu32(sj.base, C.JP["gGlobalTimer"], set_g)
        for p in pads42[j_lvl7:j_sync]: gj.step_game(p)
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while sess.u_idx < u_sync + 1294:
            sess.step_once()
        # Apply nudge on rel=1294
        u_pad = us_pads[sess.u_idx]
        gu.step_game(u_pad); sess.u_idx += 1
        jp_p = GamePad(u_pad.button, max(-127, min(127, u_pad.stick_x + best[1])), max(-127, min(127, u_pad.stick_y + best[2])))
        gj.step_game(jp_p); sess.jp_pads.append(jp_p)
        st0 = sj.stars
        max_c, max_rc = 0, 0
        first_big = None
        while sess.u_idx < v41["exit_frame"] + 60:
            sess.step_once()
            if sj.coins > max_c: max_c = sj.coins
            if sj.red_coins > max_rc: max_rc = sj.red_coins
            if first_big is None and su.pos_dist(sj) > 20.0:
                first_big = (sess.u_idx - u_sync, round(su.pos_dist(sj), 1), su.coins, sj.coins, su.red_coins, sj.red_coins)
            if sj.stars >= st0 + 2 and sj.level == 6:
                break
        hb = sj.course_stars[5]
        print(f"  [nudge1294 {label:18s}] stars={sj.stars-st0}/2 (100c={bool(hb&64)},S2={bool(hb&2)}) max_c={max_c} max_rc={max_rc} lvl={sj.level}.{sj.area} f={len(sess.jp_pads)} first_big={first_big}", flush=True)


if __name__ == "__main__":
    main()
