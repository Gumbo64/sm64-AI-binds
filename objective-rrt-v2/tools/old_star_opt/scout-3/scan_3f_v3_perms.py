#!/usr/bin/env python3
"""1T (nice -n 10) Fast 3F v3 Scanner (#353):
  1. Measures exact TTC->TTC(RANDOM=2) hub cost & tick count from V100 exit -> L14A2 spd=2 rng=0x7316!
  2. Checks V100 (sl_v100, 633f) RNG invariance & tick delta!
  3. Scans all 120 RRx5 permutations (v095, v096_onpace, v097, v098, v099) from BOTH:
       - Anchor 1: V094 0x88bd exit (rng=0x0680, #341 / #345 master_pass2)
       - Anchor 2: V094 0xf620 exit (rng=0x16c3, #344 +13f, +0f dial from @scout-6 2F!)
     to find minimum-dial (ideally 0t / <= 16t, 0f minute-hand wait!) Ordering A paths:
       V094 -> RRx5 -> V100 (FAST=1, 0f wait) -> V101..V105 (RANDOM=2, 0f wait!) -> V106 -> V107 -> V108!
  4. Also measures exact frame costs for Ordering C (Toad3 -> WMotR -> V094..V099 -> V100 -> V101..V105 -> TTC->BitS)!
"""
from __future__ import annotations

import itertools
import json
import os
import struct
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_S1 = f"{ROOT}/runs/old_star_opt/scout-1/ttc_random2"
A_BTN = 0x8000
NEUT = GamePad(0, 0, 0)
TTC_OFF = C.JP["gTTCSpeedSetting"]
AS_TMR_OFF = C.JP["sActSelectorMenuTimer"]
AS_INIT_OFF = C.JP["sInitSelectedActNum"]
SF_OFF = C.JP["sSelectionFlags"]


def read_i16(g, addr): return struct.unpack("<h", g.read_memory(addr, 2))[0]
def read_u16(g, addr): return struct.unpack("<H", g.read_memory(addr, 2))[0]
def read_sb(g): return bytes(g.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))


def rng_step(x: int) -> int:
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF


IDX = {}
_v = 0
for _i in range(65114):
    IDX[_v] = _i
    _v = rng_step(_v)


def rdist(a: int, b: int) -> int:
    return (IDX[b & 0xFFFF] - IDX[a & 0xFFFF]) % 65114


def set_rng(sj, val: int):
    import ctypes
    ctypes.c_uint16.from_address(sj.base + C.JP["gRandomSeed16"]).value = val & 0xFFFF


def load_sl(path, start):
    return list(C.load_m64(path)[1][start:])


def main():
    t0 = time.time()
    gen = SM64GameGenerator.from_file(C.JP_ROM)

    # 1. Measure exact US-matched V100 -> V101 (TTC->TTC RANDOM=2) hub cost & tick count!
    # In tools/jp_port/chain/v100.m64 (len=145950) -> v101.m64 (or US 7310M u=120xxx)!
    _, us_all = C.load_m64(C.US_M64)
    _, p100 = C.load_m64(f"{ROOT}/tools/jp_port/chain/v100.m64")
    _, p101_ref = C.load_m64(f"{OUT_S1}/v101_0x7316_live_verified.m64")
    # Also check chain/v101.m64 hub!
    _, p101_ch = C.load_m64(f"{ROOT}/tools/jp_port/chain/v101.m64")
    sl_v101_hub_ch = p101_ch[len(p100):len(p100) + 320]

    # Measure TTC->TTC RANDOM=2 hub from p100 end!
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in p100: g.step_game(p)
    snap_p100 = C.dump_mutable(gen, g)
    r_p100 = sj.rng
    print(f"[1] chain/v100 end ({len(p100)}f): L{sj.level}A{sj.area} act=0x{sj.action:x} at={sj.action_timer} pos={tuple(round(v,1) for v in sj.pos)} rng=0x{r_p100:04x}", flush=True)

    # Check how US 7310M / chain/v101 enters L14A2 RANDOM=2 from V100 exit!
    for k, p in enumerate(sl_v101_hub_ch, 1):
        g.step_game(p)
        if sj.level == 14 and sj.area == 2:
            print(f"    chain/v101 TTC->L14A2: {k}f | spd={read_u16(g, TTC_OFF)} | ticks={rdist(r_p100, sj.rng)} ({rdist(r_p100, sj.rng)%4}m4) | rng=0x{sj.rng:04x}", flush=True)
            break

    # Also test US lockstep TTC->TTC RANDOM=2 from US 7310M V100 exit!
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    # Find V100 exit in US_M64 (around u=119,000..121,500)
    u_v100_ex = None
    for i in range(122000):
        prev_l = su.level
        gu.step_game(us_all[i])
        if prev_l == 14 and su.level == 6 and su.area == 2 and su.stars == 109:
            u_v100_ex = i + 1
            break
    if u_v100_ex:
        # Advance to L14A2 in US
        u_l14a2 = None
        r_u0 = su.rng
        for j in range(350):
            gu.step_game(us_all[u_v100_ex + j])
            if su.level == 14 and su.area == 2:
                u_l14a2 = j + 1
                print(f"    US 7310M V100->V101 (u={u_v100_ex}..{u_v100_ex+u_l14a2}): {u_l14a2}f | spd={struct.unpack('<H', gu.read_memory(C.US['gTTCSpeedSetting'], 2))[0]} | ticks={rdist(r_u0, su.rng)}", flush=True)
                break
        # Replay exact US TTC->TTC(RANDOM=2) pads on JP from snap_p100!
        C.restore_mutable(gen, g, snap_p100); sj.refresh_base()
        jp_ttc2ttc = []
        # Reset gu to u_v100_ex
        gu2 = us_gen.create_game(); su2 = C.FastState(gu2, C.US)
        for i in range(u_v100_ex): gu2.step_game(us_all[i])
        sess = C.LockstepSession(gu2, u_v100_ex, g, us_all, jp_pads_out=jp_ttc2ttc, prev_jp_btn=p100[-1].button, jp_gen=gen)
        while sess.u_idx < u_v100_ex + u_l14a2 and not (sj.level == 14 and sj.area == 2):
            sess.step_once()
        ttc2ttc_ticks = rdist(r_p100, sj.rng)
        print(f"    JP Lockstep TTC->L14A2: {len(jp_ttc2ttc)}f | spd={read_u16(g, TTC_OFF)} | ticks={ttc2ttc_ticks} ({ttc2ttc_ticks%4}m4) | rng=0x{sj.rng:04x}", flush=True)

    # 2. Measure EXACT tick deltas of all 5 RR visits + V100 (sl_v100) AND check RNG invariance!
    prefix94 = list(p101_ref[:144414])
    raw_rr = {
        "v095": (load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001), 0x02),
        "v096": (load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64", 142786), 0x08),
        "v097": (load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786), 0x01),
        "v098": (load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647), 0x04),
        "v099": (load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639), 0x10),
    }
    hubs = {k: raw_rr[k][0][:272] for k in ("v096", "v097", "v098", "v099")}
    sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)

    # Replay prefix94 once to get snap94!
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for p in prefix94: g.step_game(p)
    snap94 = C.dump_mutable(gen, g)
    print(f"\n[2] Prefix94 (0x88bd): L{sj.level}A{sj.area} st={sj.stars} sf={read_u16(g, SF_OFF)} rr=0x{read_sb(g)[14]:02x} rng=0x{sj.rng:04x}", flush=True)

    # Helper to run one RR visit and measure (ok, dur, ticks, end_rng, end_sf)
    def run_rr(g, sj, name, hk):
        pads, bit = raw_rr[name]
        r0 = sj.rng
        out = 0
        for p in hubs[hk]: g.step_game(p); out += 1
        if name == "v095":
            while sj.level != 15 or read_i16(g, AS_TMR_OFF) < 10:
                g.step_game(NEUT); out += 1
            cur = g.read_memory(AS_INIT_OFF, 1)[0]
            for _ in range(max(0, cur - 1)):
                for _ in range(2): g.step_game(GamePad(0, -127, 0)); out += 1
                for _ in range(2): g.step_game(NEUT); out += 1
            for kf in range(60):
                if sj.level == 15 and sj.area == 1 and sj.action == 0x1924: break
                p = GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
                g.step_game(p); out += 1
            tail = pads[43:]
        else:
            tail = pads[272:]
        for p in tail:
            g.step_game(p); out += 1
            if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
                if (read_sb(g)[14] & bit) == bit: break
        while sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer < 2:
            g.step_game(NEUT); out += 1
        ok = (sj.level == 6 and sj.area == 2 and (read_sb(g)[14] & bit) == bit)
        return ok, out, rdist(r0, sj.rng), sj.rng, read_u16(g, SF_OFF)

    # Check tick constancy & dur of each RR visit + V100 across 3 different RNGs!
    print("[2b] Testing individual RR visit & V100 RNG-invariance & exact tick deltas:", flush=True)
    for name in ("v095", "v096", "v097", "v098", "v099"):
        for hk in ("v097", "v098", "v099"):
            res = []
            for rtest in (0x0680, 0x16c3, 0x5555):
                C.restore_mutable(gen, g, snap94); sj.refresh_base(); set_rng(sj, rtest)
                ok, dur, dt, _, sf1 = run_rr(g, sj, name, hk)
                res.append((ok, dur, dt, sf1))
            if hk == "v097" or (res[0][2] != res[1][2]) or hk == "v098":
                print(f"    {name} (hub={hk}): {res}", flush=True)

    # Test V100 (sl_v100) from RR exit across 10 different RNGs!
    v100_res = []
    for rtest in (0x0680, 0x16c3, 0x7e85, 0x1234, 0x5678, 0x9abc, 0xdead, 0xbeef, 0x3333, 0xaaaa):
        C.restore_mutable(gen, g, snap94); sj.refresh_base(); set_rng(sj, rtest)
        out = 0
        for p in sl_v100:
            g.step_game(p); out += 1
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.action_timer == 2:
                if (read_sb(g)[13] & 0x04) == 0x04: break
        ok = (sj.level == 6 and sj.area == 2 and (read_sb(g)[13] & 0x04) == 0x04)
        v100_res.append((ok, out, rdist(rtest, sj.rng)))
    print(f"    V100 (sl_v100) 10-RNG check: ok={sum(1 for x in v100_res if x[0])}/10 durs={set(x[1] for x in v100_res)} ticks={set(x[2] for x in v100_res)}", flush=True)

    # 3. Check ALL 60 valid RR permutations (v097 must run before or at v095? No, v095 sets sf, v097 sets sf=4!)
    # Actually let's check what each RR visit's tick delta is when run with hub_v096/v097/v098/v099!
    # Wait: in #341, scout-1 said "60 permutations"! Let's check ALL 120 perms with hubs in ('v097','v098') on last visit
    # using pure math first if tick deltas are RNG-independent, OR live-sim!
    # First check if ticks are RNG-independent across ALL 5 RR visits + V100!
    print(f"\nDone Phase 1 in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
