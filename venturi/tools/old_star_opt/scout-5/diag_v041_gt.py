#!/usr/bin/env python3
"""Check exact V041 failure point after rel=1345 AND test exact gt=55084 + gt mod period!"""
import ctypes, json, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator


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
    v41 = json.load(open(C.ROUTE_JSON))["visits"][41]
    _, pads42 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v042.m64"))

    u_lvl7, u_sync = 55038, 55083
    j_lvl7, j_sync = 75469, 75513

    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:u_lvl7]: gu.step_game(p)
    u_pre_rng, u_pre_gt = su.rng, su.gt
    us_ss = save_snapshot(gu)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads42[:j_lvl7]: gj.step_game(p)
    j_pre_rng, j_pre_gt = sj.rng, sj.gt
    jp_ss = save_snapshot(gj)

    def run_case(label, set_r=None, set_g=None, trace=False):
        load_snapshot(gu, us_ss); load_snapshot(gj, jp_ss)
        if set_r is not None: write_u16(sj.base, C.JP["gRandomSeed16"], set_r)
        if set_g is not None: write_u32(sj.base, C.JP["gGlobalTimer"], set_g)
        for ui in range(u_lvl7, u_sync): gu.step_game(us_pads[ui])
        for ji in range(j_lvl7, j_sync): gj.step_game(pads42[ji])
        gt_after = sj.gt
        rng_after = sj.rng
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        st0 = sj.stars
        max_rc = 0
        max_c = 0
        div_events = []
        while sess.u_idx < v41["exit_frame"] + 60:
            sess.step_once()
            rel = sess.u_idx - u_sync
            if sj.red_coins > max_rc: max_rc = sj.red_coins
            if sj.coins > max_c: max_c = sj.coins
            d = su.pos_dist(sj)
            if trace and rel >= 1345 and d > 50.0 and len(div_events) < 8:
                div_events.append((rel, round(d, 1), su.coins, sj.coins, su.red_coins, sj.red_coins, hex(su.action), hex(sj.action), tuple(round(x) for x in su.pos), tuple(round(x) for x in sj.pos)))
            if sj.stars >= st0 + 2 and sj.level == 6:
                break
        hmc_bits = sj.course_stars[5]
        s2, s100 = bool(hmc_bits & 2), bool(hmc_bits & 64)
        print(f"  [{label:22s}] after=(rng=0x{rng_after:04x},gt={gt_after}) stars={sj.stars-st0}/2 (100c={s100},S2={s2}) max_c={max_c} max_rc={max_rc} lvl={sj.level}.{sj.area} f={len(sess.jp_pads)}", flush=True)
        for ev in div_events[:5]:
            print(f"    div: rel={ev[0]} d={ev[1]} c={ev[2]}/{ev[3]} rc={ev[4]}/{ev[5]} act={ev[6]}/{ev[7]} U={ev[8]} J={ev[9]}", flush=True)
        return s2 and s100 and sj.level == 6

    # 1. Trace raw_jp and exact pre_us_rng + exact gt=55084 (u_pre_gt + 1)!
    run_case("raw_jp", trace=True)
    run_case("exact_rng_exact_gt", set_r=u_pre_rng, set_g=u_pre_gt + 1, trace=True)
    run_case("exact_rng_gt+0", set_r=u_pre_rng, set_g=u_pre_gt, trace=True)
    run_case("exact_rng_gt+2", set_r=u_pre_rng, set_g=u_pre_gt + 2, trace=True)

    # 2. Check gt sensitivity around jp_gt (0..64) with exact us_rng!
    hits = []
    for dgt in range(0, 64):
        load_snapshot(gu, us_ss); load_snapshot(gj, jp_ss)
        write_u16(sj.base, C.JP["gRandomSeed16"], u_pre_rng)
        write_u32(sj.base, C.JP["gGlobalTimer"], j_pre_gt + dgt)
        for ui in range(u_lvl7, u_sync): gu.step_game(us_pads[ui])
        for ji in range(j_lvl7, j_sync): gj.step_game(pads42[ji])
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        st0 = sj.stars
        while sess.u_idx < v41["exit_frame"] + 60:
            sess.step_once()
            if sj.stars >= st0 + 2 and sj.level == 6:
                break
        hmc_bits = sj.course_stars[5]
        if bool(hmc_bits & 2) and bool(hmc_bits & 64) and sj.level == 6:
            hits.append((dgt, sj.gt - su.gt, len(sess.jp_pads)))
    print(f"\n  PASSING dgt in [0..63] with exact us_rng: {hits}", flush=True)


if __name__ == "__main__":
    main()
