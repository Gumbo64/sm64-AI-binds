#!/usr/bin/env python3
"""Diagnose exact V041 (HMC:100c+S2) & V040 (CotMC:S1) divergence from chain/v040.m64 & chain/v039.m64."""
import json, os, struct, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import ctypes
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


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


def get_us_visit_entry(us_gen, us_pads, visit):
    g = us_gen.create_game()
    s = C.FastState(g, C.US)
    u0 = visit["entry_frame"]
    u1 = visit["exit_frame"]
    for p in us_pads[:u0]:
        g.step_game(p)
    u_sync = u0
    for f in range(u0, min(u1, u0 + 180)):
        if s.level == visit["level"] and s.area == 1 and not s.act_select:
            u_sync = f
            break
        g.step_game(us_pads[f])
    return g, s, u_sync


def write_u16(base, addr, val):
    import ctypes
    ctypes.c_uint16.from_address(base + addr).value = val & 0xFFFF


def write_u32(base, addr, val):
    import ctypes
    ctypes.c_uint32.from_address(base + addr).value = val & 0xFFFFFFFF


def run_v041_diag(jp_gen, us_gen, us_pads, visits):
    v41 = visits[41]
    print(f"=== V041 (HMC A{v41['act']}): US entry={v41['entry_frame']} exit={v41['exit_frame']} dur={v41['duration']} ===", flush=True)

    # Extract exact HMC entry from chain/v042.m64 (which starts from chain/v040.m64!)
    hdr_j, pads40 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v040.m64"))
    _, pads42 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v042.m64"))
    print(f"  chain/v040 len={len(pads40)}, chain/v042 len={len(pads42)}, same_prefix={pads40 == pads42[:len(pads40)]}", flush=True)

    # Replay chain/v042 from v040 end to first in-course HMC frame
    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    for p in pads40:
        gj.step_game(p)
    print(f"  v040 end @{len(pads40)}: lvl={sj.level}.{sj.area} st={sj.stars} rng=0x{sj.rng:04x} gt={sj.gt} pos={sj.pos} act=0x{sj.action:x}", flush=True)

    hmc_cut = None
    for i in range(len(pads40), min(len(pads42), len(pads40) + 600)):
        gj.step_game(pads42[i])
        if sj.level == 7 and sj.area == 1 and not sj.act_select:
            hmc_cut = i + 1
            break
    print(f"  v042 HMC entry @{hmc_cut}: lvl={sj.level}.{sj.area} act={sj.act} st={sj.stars} rng=0x{sj.rng:04x} gt={sj.gt} pos={sj.pos} act_code=0x{sj.action:x}(t={sj.action_timer})", flush=True)

    gu, su, u_sync = get_us_visit_entry(us_gen, us_pads, v41)
    print(f"  US V041 entry @{u_sync}: lvl={su.level}.{su.area} act={su.act} st={su.stars} rng=0x{su.rng:04x} gt={su.gt} pos={su.pos} act_code=0x{su.action:x}(t={su.action_timer})", flush=True)

    # Save states at exact entry (aligned action_timer)
    while sj.action == su.action and sj.action_timer < su.action_timer:
        gj.step_game(C.NEUTRAL_PAD); hmc_cut += 1
    while sj.action == su.action and su.action_timer < sj.action_timer:
        gu.step_game(us_pads[u_sync]); u_sync += 1
    us_rng_target = su.rng
    us_gt_target = su.gt
    jp_rng_orig = sj.rng
    jp_gt_orig = sj.gt
    print(f"  ALIGNED: dist={su.pos_dist(sj):.3f} US(rng=0x{us_rng_target:04x}, gt={us_gt_target}) JP(rng=0x{jp_rng_orig:04x}, gt={jp_gt_orig}) gt_diff={jp_gt_orig - us_gt_target}", flush=True)

    us_ss = save_snapshot(gu)
    jp_ss = save_snapshot(gj)

    def test_lockstep(label, set_rng=None, set_gt=None, trace_div=False):
        load_snapshot(gu, us_ss)
        load_snapshot(gj, jp_ss)
        if set_rng is not None:
            write_u16(sj.base, C.JP["gRandomSeed16"], set_rng)
        if set_gt is not None:
            write_u32(sj.base, C.JP["gGlobalTimer"], set_gt)
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        st0 = sj.stars
        first_big = None
        first_coin_diff = None
        while sess.u_idx < v41["exit_frame"] + 60:
            sess.step_once()
            rel = sess.u_idx - u_sync
            d = su.pos_dist(sj)
            if first_coin_diff is None and su.coins != sj.coins:
                first_coin_diff = (rel, su.coins, sj.coins, su.pos, sj.pos, su.rng, sj.rng)
            if first_big is None and d > 15.0:
                first_big = (rel, d, su.coins, sj.coins, su.red_coins, sj.red_coins, su.pos, sj.pos, su.action, sj.action)
                if trace_div:
                    print(f"    [FIRST_BIG {label}] rel={rel} d={d:.1f} U(c={su.coins} rc={su.red_coins} act=0x{su.action:x} pos=({su.pos[0]:.0f},{su.pos[1]:.0f},{su.pos[2]:.0f})) J(c={sj.coins} rc={sj.red_coins} act=0x{sj.action:x} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}))", flush=True)
            if sj.stars >= st0 + 2 and sj.level == 6:
                break
        hmc_bits = sj.course_stars[5]
        s2 = bool(hmc_bits & (1 << 1))
        s100 = bool(hmc_bits & (1 << 6))
        print(f"  [{label:22s}] stars={sj.stars-st0}/2 (100c={s100}, S2={s2}) lvl={sj.level}.{sj.area} c={sj.coins} rc={sj.red_coins} f={len(sess.jp_pads)} first_coin={first_coin_diff[:3] if first_coin_diff else None} first_big={first_big[:2] if first_big else None}", flush=True)
        return sj.stars - st0 >= 2 and s2 and s100 and sj.level == 6

    test_lockstep("raw_jp", trace_div=True)
    test_lockstep("us_rng_only", set_rng=us_rng_target, trace_div=True)
    test_lockstep("us_gt_only", set_gt=us_gt_target, trace_div=True)
    test_lockstep("us_rng+us_gt", set_rng=us_rng_target, set_gt=us_gt_target, trace_div=True)

    # Scan gt shifts around jp_gt_orig with us_rng_target (0..120f!) to see period / how many gt phases pass!
    passing_dgts = []
    for dgt in range(0, 120):
        load_snapshot(gu, us_ss); load_snapshot(gj, jp_ss)
        write_u16(sj.base, C.JP["gRandomSeed16"], us_rng_target)
        write_u32(sj.base, C.JP["gGlobalTimer"], jp_gt_orig + dgt)
        sess = C.LockstepSession(gu, u_sync, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        st0 = sj.stars
        while sess.u_idx < v41["exit_frame"] + 60:
            sess.step_once()
            if sj.stars >= st0 + 2 and sj.level == 6:
                break
        hmc_bits = sj.course_stars[5]
        ok = (sj.stars - st0 >= 2) and bool(hmc_bits & 2) and bool(hmc_bits & 64) and sj.level == 6
        if ok:
            passing_dgts.append(dgt)
    print(f"  PASSING dgt in [0..119] (with us_rng): {passing_dgts[:40]} (total {len(passing_dgts)}/120)", flush=True)


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]
    run_v041_diag(jp_gen, us_gen, us_pads, visits)


if __name__ == "__main__":
    main()
