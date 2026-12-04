#!/usr/bin/env python3
"""Pinpoint exact V041 divergence at rel=1310..1340 AND test pre-load RNG/GT match + exact frame trace."""
import ctypes, json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def write_u16(base, addr, val):
    ctypes.c_uint16.from_address(base + addr).value = val & 0xFFFF


def write_u32(base, addr, val):
    ctypes.c_uint32.from_address(base + addr).value = val & 0xFFFFFFFF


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
    if stack:
        ctypes.memmove(base, stack, len(stack))
    if heap:
        ctypes.memmove(base + heap_start, heap, len(heap))


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]
    v41 = visits[41]

    # 1. Inspect exact US vs JP course load frames (from BEFORE act_select closes!)
    _, pads40 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v040.m64"))
    _, pads42 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v042.m64"))

    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:v41["entry_frame"] - 5]:
        gu.step_game(p)
    print("=== US around V041 entry ===", flush=True)
    u_lvl7 = None
    for f in range(v41["entry_frame"] - 5, v41["entry_frame"] + 60):
        gu.step_game(us_pads[f])
        if su.level == 7 and u_lvl7 is None:
            u_lvl7 = f
            print(f"  US first lvl=7 @f={f}: area={su.area} act_sel={su.act_select} rng=0x{su.rng:04x} gt={su.gt} act=0x{su.action:x}", flush=True)
        if su.level == 7 and su.area == 1 and not su.act_select:
            u_sync = f + 1
            print(f"  US first playable 7.1 @f={u_sync}: rng=0x{su.rng:04x} gt={su.gt} act=0x{su.action:x}(t={su.action_timer}) pos={su.pos}", flush=True)
            break

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads40:
        gj.step_game(p)
    j_lvl7 = None
    j_pre_load = None
    for i in range(len(pads40), len(pads40) + 500):
        prev_lvl = sj.level
        gj.step_game(pads42[i])
        if sj.level == 7 and prev_lvl != 7 and j_lvl7 is None:
            j_lvl7 = i + 1
            print(f"  JP first lvl=7 @f={j_lvl7}: area={sj.area} act_sel={sj.act_select} rng=0x{sj.rng:04x} gt={sj.gt} act=0x{sj.action:x}", flush=True)
        if sj.level == 7 and sj.area == 1 and not sj.act_select:
            j_sync = i + 1
            print(f"  JP first playable 7.1 @f={j_sync}: rng=0x{sj.rng:04x} gt={sj.gt} act=0x{sj.action:x}(t={sj.action_timer}) pos={sj.pos}", flush=True)
            break

    # 2. Trace EXACT frames rel=1305..1345 on raw_jp to see WHY rel=1315/1331 diverged!
    gu2 = us_gen.create_game(); su2 = C.FastState(gu2, C.US)
    for p in us_pads[:u_sync]: gu2.step_game(p)
    gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
    for p in pads42[:j_sync]: gj2.step_game(p)
    print(f"\n=== Frame-by-frame trace around rel=1305..1345 (raw_jp, dist0={su2.pos_dist(sj2):.3f}) ===", flush=True)
    sess = C.LockstepSession(gu2, u_sync, gj2, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < u_sync + 1350:
        sess.step_once()
        rel = sess.u_idx - u_sync
        if 1305 <= rel <= 1345:
            d = su2.pos_dist(sj2)
            print(f"  rel={rel:4d} d={d:6.2f} U(c={su2.coins:2d} act=0x{su2.action:08x} pos=({su2.pos[0]:6.1f},{su2.pos[1]:5.1f},{su2.pos[2]:6.1f})) | J(c={sj2.coins:2d} act=0x{sj2.action:08x} pos=({sj2.pos[0]:6.1f},{sj2.pos[1]:5.1f},{sj2.pos[2]:6.1f}))", flush=True)

    # 3. Also test setting RNG/GT RIGHT BEFORE act_select closes (at j_lvl7 - 1, BEFORE 7.1 objects spawn!)
    print("\n=== Testing pre-load RNG/GT injection (at exact level=7 load boundary) ===", flush=True)
    gu_pre = us_gen.create_game(); su_pre = C.FastState(gu_pre, C.US)
    for p in us_pads[:u_lvl7]: gu_pre.step_game(p)
    u_pre_rng, u_pre_gt = su_pre.rng, su_pre.gt
    print(f"  US @u_lvl7={u_lvl7}: rng=0x{u_pre_rng:04x} gt={u_pre_gt}", flush=True)

    gj_pre = jp_gen.create_game(); sj_pre = C.FastState(gj_pre, C.JP)
    for p in pads42[:j_lvl7]: gj_pre.step_game(p)
    j_pre_rng, j_pre_gt = sj_pre.rng, sj_pre.gt
    print(f"  JP @j_lvl7={j_lvl7}: rng=0x{j_pre_rng:04x} gt={j_pre_gt} (d_frames to playable: US={u_sync-u_lvl7}, JP={j_sync-j_lvl7})", flush=True)

    us_ss = save_snapshot(gu_pre)
    jp_ss = save_snapshot(gj_pre)

    for label, set_r, set_g in [
        ("pre_us_rng_only", u_pre_rng, None),
        ("pre_us_gt_only", None, u_pre_gt),
        ("pre_us_rng+us_gt", u_pre_rng, u_pre_gt),
    ]:
        load_snapshot(gu_pre, us_ss); load_snapshot(gj_pre, jp_ss)
        if set_r is not None: write_u16(sj_pre.base, C.JP["gRandomSeed16"], set_r)
        if set_g is not None: write_u32(sj_pre.base, C.JP["gGlobalTimer"], set_g)
        # Advance both to playable 7.1
        ui = u_lvl7
        while ui < u_sync:
            gu_pre.step_game(us_pads[ui]); ui += 1
        ji = j_lvl7
        while ji < j_sync:
            gj_pre.step_game(pads42[ji]); ji += 1
        print(f"  [{label}] after load: US(rng=0x{su_pre.rng:04x}, gt={su_pre.gt}) JP(rng=0x{sj_pre.rng:04x}, gt={sj_pre.gt})", flush=True)
        sess = C.LockstepSession(gu_pre, u_sync, gj_pre, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        st0 = sj_pre.stars
        first_big = None
        while sess.u_idx < v41["exit_frame"] + 60:
            sess.step_once()
            if first_big is None and su_pre.pos_dist(sj_pre) > 15.0:
                first_big = (sess.u_idx - u_sync, round(su_pre.pos_dist(sj_pre), 1), su_pre.coins, sj_pre.coins)
            if sj_pre.stars >= st0 + 2 and sj_pre.level == 6:
                break
        hmc_bits = sj_pre.course_stars[5]
        print(f"    -> stars={sj_pre.stars-st0}/2 (100c={bool(hmc_bits&64)}, S2={bool(hmc_bits&2)}) lvl={sj_pre.level}.{sj_pre.area} c={sj_pre.coins} rc={sj_pre.red_coins} f={len(sess.jp_pads)} first_big={first_big}", flush=True)


if __name__ == "__main__":
    main()
