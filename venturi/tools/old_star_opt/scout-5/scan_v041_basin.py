#!/usr/bin/env python3
"""Scan V041 pass rate with nudge1294 over (a) dgt in [0..63] with us_rng, (b) random rng with jp_gt!"""
import ctypes, json, os, random, sys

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
    j_pre_gt = sj.gt
    jp_pre_ss = save_snapshot(gj)

    def eval_v41(set_r, set_g, dx=-4, dy=-4):
        load_snapshot(gu, us_ss0)
        load_snapshot(gj, jp_pre_ss)
        if set_r is not None: wu16(sj.base, C.JP["gRandomSeed16"], set_r)
        if set_g is not None: wu32(sj.base, C.JP["gGlobalTimer"], set_g)
        for p in pads42[j_lvl7:j_sync]: gj.step_game(p)
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while sess.u_idx < u_sync + 1294:
            sess.step_once()
        u_pad = us_pads[sess.u_idx]
        gu.step_game(u_pad); sess.u_idx += 1
        jp_p = GamePad(u_pad.button, max(-127, min(127, u_pad.stick_x + dx)), max(-127, min(127, u_pad.stick_y + dy)))
        gj.step_game(jp_p); sess.jp_pads.append(jp_p)
        st0 = sj.stars
        while sess.u_idx < v41["exit_frame"] + 60:
            sess.step_once()
            if sj.stars >= st0 + 2 and sj.level == 6:
                break
        hb = sj.course_stars[5]
        return bool(hb & 64) and bool(hb & 2) and sj.level == 6, sj.coins, sj.red_coins, len(sess.jp_pads)

    # 1. Scan dgt in [0..63] with exact us_rng!
    gt_hits = []
    for dgt in range(0, 64):
        ok, c, rc, nf = eval_v41(ur, j_pre_gt + dgt)
        if ok:
            gt_hits.append((dgt, nf))
    print(f"1) dgt in [0..63] with exact us_rng=0x{ur:04x}: {len(gt_hits)}/64 PASS -> {gt_hits[:20]}", flush=True)

    # 2. Scan 100 random RNG seeds with jp_gt UNCHANGED (dgt=0)!
    rng = random.Random(42)
    rng_hits = []
    near_hits = 0
    for i in range(100):
        seed = rng.randrange(0, 65536)
        ok, c, rc, nf = eval_v41(seed, None)
        if ok:
            rng_hits.append((hex(seed), nf))
        elif c >= 99 and rc == 8:
            near_hits += 1
    print(f"2) 100 random RNGs with jp_gt unchanged (dgt=0): {len(rng_hits)}/100 PASS (near 99c/8rc={near_hits}) -> {rng_hits[:10]}", flush=True)

    # 3. Also test 50 random RNGs with best passing dgt (if any)!
    if gt_hits:
        dgt0 = gt_hits[0][0]
        rng_hits2 = []
        for i in range(50):
            seed = rng.randrange(0, 65536)
            ok, c, rc, nf = eval_v41(seed, j_pre_gt + dgt0)
            if ok:
                rng_hits2.append((hex(seed), nf))
        print(f"3) 50 random RNGs with dgt={dgt0}: {len(rng_hits2)}/50 PASS -> {rng_hits2[:10]}", flush=True)


if __name__ == "__main__":
    main()
