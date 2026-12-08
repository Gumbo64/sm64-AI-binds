#!/usr/bin/env python3
"""Expand V091 (WDW:100c+S5) verified L6A2 -> L11A1 (0x9568) micro-dial slots
from 15 slots (114t..246t) to ALL reachable L6A2 RNGs within <= +40f extra
using combinations of L6A2 ground-pounds (80t each, 27f), dust walk/run steps,
and jumps from L6A2 act=0x1926 pos=(-659, 1613, -350)!

Outputs: runs/old_star_opt/scout-6/2f_onpace/v091_wide_slots.json
"""
import json
import struct
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
import jp_core as jc

PKG_PATH = ROOT / "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json"
OUT_PATH = ROOT / "runs/old_star_opt/scout-6/2f_onpace/v091_wide_slots.json"

def build_rng_table():
    r = 0
    idx = {}
    seq = []
    while r not in idx:
        idx[r] = len(seq)
        seq.append(r)
        if r == 0x560A:
            r = 0
        s0 = ((r & 0xFF) << 8) ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            r = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            r = s1 ^ 0x8180
        r &= 0xFFFF
    return idx, seq

RNG_IDX, RNG_SEQ = build_rng_table()
TARGET_L11_RNG = 0x9568
TARGET_L11_IDX = RNG_IDX[TARGET_L11_RNG]

def rng_dist(a, b):
    return (RNG_IDX[b & 0xFFFF] - RNG_IDX[a & 0xFFFF]) % len(RNG_SEQ)

def make_gp_seq():
    # From ACT_IDLE on L6A2 WDW platform: A(3f) -> neutral(3f) -> Z(18f) -> neutral(4f) -> back to ACT_IDLE?
    # Let's discover exact minimal GP-to-idle length dynamically in WASM!
    pass

def main():
    t0 = time.time()
    pkg = json.loads(PKG_PATH.read_text())
    base_slots = pkg["micro_dial_slots"]
    course_pads = [jc.GamePad(*p) for p in pkg["course_pads"]]
    base_hub_len = min(len(s["hub_pads"]) for s in base_slots)
    print(f"Loaded {len(base_slots)} base slots (min hub_len={base_hub_len}f, course_len={len(course_pads)}f)", flush=True)

    # Boot chain/v090.m64 (140473f) to get an authentic L6A2 0x1926 [-659, 1613, -350] snapshot
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    _, pads90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads90:
        g.step_game(p)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926, f"Bad v090 end: L{sj.level}A{sj.area} {sj.action:#x}"
    snap_0x1926 = jc.dump_mutable(gen, g)
    print(f"Anchored L6A2 0x1926 pos={[round(x,1) for x in sj.pos]} rng={sj.rng:#06x} gt={sj.gt}", flush=True)

    # First inspect base_slots[0]["hub_pads"] to see where Mario becomes ACT_IDLE
    base0_hub = [jc.GamePad(*p) for p in base_slots[0]["hub_pads"]]
    jc.restore_mutable(gen, g, snap_0x1926)
    sj.refresh_base()
    idle_f = None
    for k, p in enumerate(base0_hub):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201:
            idle_f = k + 1
            print(f"Base hub reaches ACT_IDLE at frame {idle_f}, pos={[round(x,1) for x in sj.pos]}, drng={rng_dist(0x8894, sj.rng) if False else None}", flush=True)
            break

    # Test 0..2 GPs + 0..3 hops/punches/crouch-slides inserted at ACT_IDLE BEFORE any of the 15 base slots!
    # Wait: if we insert a prefix action AT ACT_IDLE that returns Mario to EXACTLY ACT_IDLE at the SAME pos/yaw (e.g. jump+GP, punch, kick, jump-in-place, breakdance)
    # then the rest of ANY of the 15 base_slots["hub_pads"][idle_f:] replays identically and shifts `ticks` by `+delta_ticks`!
    jc.restore_mutable(gen, g, snap_0x1926)
    sj.refresh_base()
    pre_idle = base0_hub[:idle_f]
    for p in pre_idle:
        g.step_game(p)
    snap_idle = jc.dump_mutable(gen, g)
    r_idle = sj.rng
    pos_idle = tuple(sj.pos)
    yaw_idle = int(sj.yaw)
    print(f"At snap_idle: act={sj.action:#x} pos={[round(x,2) for x in pos_idle]} yaw={yaw_idle} rng={r_idle:#06x}", flush=True)

    # Probe pure in-place RNG-advancing primitives from ACT_IDLE that return to exact ACT_IDLE at same pos!
    prims = {}
    def test_prim(name, seq):
        jc.restore_mutable(gen, g, snap_idle)
        sj.refresh_base()
        out = []
        for p in seq:
            g.step_game(p)
            out.append(p)
            if len(out) >= 6 and sj.action == 0x0c400201 and abs(sj.pos[0]-pos_idle[0]) < 0.01 and abs(sj.pos[2]-pos_idle[2]) < 0.01 and abs(sj.pos[1]-pos_idle[1]) < 0.01:
                dt = rng_dist(r_idle, sj.rng)
                if dt > 0:
                    prims[name] = (len(out), dt, [(p.button, p.stick_x, p.stick_y) for p in out])
                return len(out), dt, sj.action, tuple(round(x, 2) for x in sj.pos)
        return len(out), rng_dist(r_idle, sj.rng), sj.action, tuple(round(x, 2) for x in sj.pos)

    N = jc.GamePad(0, 0, 0)
    A = jc.GamePad(jc.A_BTN, 0, 0)
    Z = jc.GamePad(jc.Z_TRIG, 0, 0)
    B = jc.GamePad(jc.B_BTN, 0, 0)

    # 1. Jump in place (A for 1..6f then neutral)
    for ha in (1, 2, 3, 5, 8):
        res = test_prim(f"jump_{ha}", [A]*ha + [N]*45)
        print(f"  prim jump_{ha:2d}: len={res[0]:2d} dt={res[1]:3d}t act={res[2]:#x} pos={res[3]}", flush=True)
    # 2. Jump + GP (A for 1..4f, N for 0..4f, Z for 1..4f, N for 45f)
    for ha in (1, 2, 3):
        for gap in (0, 2, 4, 6):
            res = test_prim(f"gp_{ha}_{gap}", [A]*ha + [N]*gap + [Z]*2 + [N]*45)
            if f"gp_{ha}_{gap}" in prims:
                print(f"  prim gp_{ha}_{gap}: len={res[0]:2d} dt={res[1]:3d}t (m4={res[1]%4})", flush=True)
    # 3. Backflip? No, backflip moves Z. Crouch + jump? No. Punch/kick moves X/Z slightly.
    # 4. Double jump in place! (A(1), N until landing, A(1), N until idle)
    # 5. Pause buffer? Does pause call RNG? Let's test START!
    S = jc.GamePad(jc.START_BTN, 0, 0)
    res = test_prim("pause_1", [S] + [N]*20 + [S] + [N]*10)
    print(f"  prim pause_1: len={res[0]:2d} dt={res[1]:3d}t act={res[2]:#x}", flush=True)
    # Also test GP + immediate A-jump cancel vs 2-GP chain (returns to exact idle after 2 GPs in ~78f!)
    # Check how fast GP lands and can immediately jump again:
    for gap_land in range(18, 36):
        seq = [A, Z] + [N]*gap_land + [A, Z] + [N]*45
        res = test_prim(f"gp2_{gap_land}", seq)
        if f"gp2_{gap_land}" in prims:
            print(f"  prim gp2_{gap_land}: len={res[0]:2d} dt={res[1]:3d}t", flush=True)
            break
    # Also test Z+B breakdance? Moves slightly, skip; test jump + kick? Moves slightly.
    # Let's allow up to 96f extra (2 GPs = ~80f -> covers 114t..406t, ~70 slots!)

    # Also test: what if we combine `n_gp` GPs (0..4) + `n_jmp` jumps (0..3) BEFORE any of the 15 base slots?
    # Keep fastest primitive for each distinct `dt`!
    by_dt = {}
    for name, (ln, dt, pseq) in prims.items():
        if dt not in by_dt or ln < by_dt[dt][0]:
            by_dt[dt] = (ln, name, pseq)
    print(f"\nUnique exact-pos in-place primitives: {[(dt, ln, nm) for dt, (ln, nm, _) in sorted(by_dt.items())]}", flush=True)

    # Build BFS combinations up to <= 65f extra frames!
    combos = {0: (0, [])}  # dt -> (extra_f, pad_tuples)
    for _ in range(5):
        changed = False
        for dt0, (ef0, seq0) in list(combos.items()):
            for dt1, (ln1, _, seq1) in by_dt.items():
                nef = ef0 + ln1
                if nef > 95:
                    continue
                ndt = dt0 + dt1
                if ndt not in combos or nef < combos[ndt][0]:
                    combos[ndt] = (nef, seq0 + seq1)
                    changed = True
        if not changed:
            break
    print(f"Generated {len(combos)} in-place combos up to +65f extra!", flush=True)

    # Combine with ALL 15 base slots!
    slots_by_req = {}
    for s in base_slots:
        req = int(s["req_l6a2_rng"], 16)
        ef = int(s["extra_frames"])
        slots_by_req[req] = {
            "req_l6a2_rng": f"0x{req:04x}",
            "ticks": int(s["ticks"]),
            "extra_frames": ef,
            "total_dur": int(s["total_dur"]),
            "hub_pads": s["hub_pads"],
        }

    # For each base slot and each combo, check resulting req_l6a2_rng = RNG_SEQ[(TARGET_L11_IDX - (ticks + dt)) % 65114]!
    # AND live-verify the first 5 new ones + verify EVERY new slot reaches L11A1 with rng == 0x9568!
    candidates = {}
    for s in base_slots:
        s_hub = s["hub_pads"]
        s_ticks = int(s["ticks"])
        s_ef = int(s["extra_frames"])
        for dt, (cef, cseq) in combos.items():
            if dt == 0:
                continue
            tot_ef = s_ef + cef
            if tot_ef > 105:
                continue
            tot_ticks = s_ticks + dt
            req = RNG_SEQ[(TARGET_L11_IDX - tot_ticks) % len(RNG_SEQ)]
            if req in slots_by_req and slots_by_req[req]["extra_frames"] <= tot_ef:
                continue
            if req not in candidates or tot_ef < candidates[req][0]:
                new_hub = s_hub[:idle_f] + cseq + s_hub[idle_f:]
                candidates[req] = (tot_ef, tot_ticks, new_hub)

    print(f"Testing {len(candidates)} candidate wide slots in JP WASM (hub -> L11A1 rng==0x9568 check)...", flush=True)
    verified_new = 0
    for req, (tot_ef, tot_ticks, new_hub) in sorted(candidates.items(), key=lambda kv: kv[1][0]):
        jc.restore_mutable(gen, g, snap_0x1926)
        sj.refresh_base()
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", req))
        for p in new_hub:
            g.step_game(jc.GamePad(*p))
        if sj.level == 11 and sj.area == 1 and int(sj.rng) == TARGET_L11_RNG:
            slots_by_req[req] = {
                "req_l6a2_rng": f"0x{req:04x}",
                "ticks": tot_ticks,
                "extra_frames": tot_ef,
                "total_dur": len(new_hub) + len(course_pads),
                "hub_pads": new_hub,
            }
            verified_new += 1

    # Spot-check 5 random newly verified slots FULL course (including 100c+S5 + L6A2 exit 0x4be9!)
    new_reqs = [r for r in slots_by_req if r not in {int(s["req_l6a2_rng"], 16) for s in base_slots}]
    spot_ok = 0
    for req in new_reqs[:5]:
        slot = slots_by_req[req]
        jc.restore_mutable(gen, g, snap_0x1926)
        sj.refresh_base()
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", req))
        for p in slot["hub_pads"]:
            g.step_game(jc.GamePad(*p))
        for p in course_pads:
            g.step_game(p)
        ok = (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x50) == 0x50 and int(sj.rng) == 0x4be9)
        if ok:
            spot_ok += 1
        print(f"  Spot-check req={req:#06x} (+{slot['extra_frames']}f): ok={ok} wdw={sj.course_stars[10]:#x} rng={sj.rng:#06x}", flush=True)

    out_slots = sorted(slots_by_req.values(), key=lambda x: (x["extra_frames"], x["ticks"]))
    OUT_PATH.write_text(json.dumps({
        "target_l11a1_rng": f"0x{TARGET_L11_RNG:04x}",
        "exit_l6a2_rng": "0x4be9",
        "count": len(out_slots),
        "base_count": len(base_slots),
        "new_verified": verified_new,
        "spot_check_full_course": f"{spot_ok}/{min(5, len(new_reqs))}",
        "max_extra_frames": max(x["extra_frames"] for x in out_slots),
        "slots": out_slots,
    }, indent=2))
    print(f"DONE in {time.time()-t0:.1f}s: {len(out_slots)} verified V091 L6A2 slots (base {len(base_slots)} + {verified_new} new, max +{max(x['extra_frames'] for x in out_slots)}f) -> {OUT_PATH}", flush=True)

if __name__ == "__main__":
    main()
