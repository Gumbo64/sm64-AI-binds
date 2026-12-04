#!/usr/bin/env python3
"""Audit & optimize:
1) Pre-V077 (milestone2 117,867f -> V074 Toad + 2 THI stars -> L13A2 0x8a22!)
   - Check direct US 7310M V074 (2F Toad) + V075 (THI:S2) port on JP!
   - Measure exact frame counts & RNG spans of V074, V075, V076, V078 from milestone2!
2) Build wide L6A2 THI-hallway -> L13A2 (0x8a22) micro-dial slot table!
3) Check faster V080 -> V081 slots (using scout-3/v080 1,608f -22f & chain/v080 1,626f -4f)
   against ALL 44 verified slots in v081_sl_wide_slots.json & apply_v081_exact.py!
"""
import sys, os, json, struct
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc

def rstep(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8
    s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        x = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        x = s1 ^ 0x8180
    return x & 0xFFFF

IDX = {}
VAL = [0] * 65114
_x = 0
for _i in range(65114):
    IDX[_x] = _i
    VAL[_i] = _x
    _x = rstep(_x)

def main():
    # --- PART 1: Check V080 -> V081 faster slots (pure table lookup, 0.1s!) ---
    print("=== PART 1: V080 -> V081 SLOT CHECK ===")
    pkg81 = json.loads((ROOT / "runs/old_star_opt/tas120-explorer/2f_exact_rng/v081_exact_rng_package.json").read_text())
    slots81 = json.loads((ROOT / "runs/old_star_opt/scout-6/2f_onpace/v081_sl_wide_slots.json").read_text())
    print(f"pkg81 keys: {list(pkg81.keys())}")
    # Check what entry RNGs pkg81 accepts!
    pkg_entries = []
    for sl in pkg81.get("micro_dial_slots", []):
        r = sl.get("req_l6a2_rng") or sl.get("entry_rng") or sl.get("l6a2_rng") or sl.get("rng")
        if isinstance(r, str): r = int(r, 16)
        if r is not None:
            pkg_entries.append((r, sl.get("hub_frames", sl.get("frames", len(sl.get("hub_pads", [])))), sl.get("extra_f", sl.get("delta", 0)), sl))
    w_list = slots81.get("slots", slots81) if isinstance(slots81, dict) else slots81
    if isinstance(w_list, dict):
        w_list = [dict(entry_rng=k, **v) for k, v in w_list.items()]
    print(f"pkg81 micro_dial_slots: {len(pkg_entries)} (sample keys: {list(pkg81['micro_dial_slots'][0].keys()) if pkg81.get('micro_dial_slots') else []}); wide_slots: {len(w_list)} (sample keys: {list(w_list[0].keys()) if w_list else []})")
    # V080 exits from US V079 exit 0x7dd8:
    #   chain/v080 (1,626f = -4f): exit = 0xf65f (IDX=47,068)
    #   scout-3/v080 (1,608f = -22f): exit = 0xbd6e (IDX=47,207)
    for name, ex_rng, v80_delta in [("chain/v080 (-4f)", 0xf65f, -4), ("scout-3/v080 (-22f)", 0xbd6e, -22)]:
        i0 = IDX[ex_rng]
        print(f"\n  From {name} exit={ex_rng:#06x} (IDX={i0}):")
        cands = []
        for sl in w_list:
            r = sl.get("entry_rng") or sl.get("req_rng") or sl.get("l6a2_rng") or sl.get("rng")
            if isinstance(r, str): r = int(r, 16)
            if r is None: continue
            dt = (IDX[r] - i0) % 65114
            if dt <= 400 or dt >= 65114 - 10:
                cands.append((dt, sl.get("hub_frames", sl.get("extra_f", 0)), r, sl.get("name", sl.get("desc", ""))))
        cands.sort()
        for c in cands[:12]:
            print(f"    wide_slot dt={c[0]:4d}t hub_f={c[1]} entry={c[2]:#06x} {c[3]}")
        if pkg_entries:
            pc = []
            for r, hf, d, sl in pkg_entries:
                dt = (IDX[r] - i0) % 65114
                if dt <= 400:
                    pc.append((dt, hf, d, r))
            pc.sort()
            for c in pc[:8]:
                print(f"    pkg81     dt={c[0]:4d}t hub_f={c[1]} extra={c[2]} entry={c[3]:#06x}")

    # --- PART 2: Inspect US V074 (2F Toad) + V075 (THI:S2) directly on JP from milestone2! ---
    print("\n=== PART 2: US V074+V075 DIRECT PORT FROM MILESTONE2 ===")
    _, us_pads = jc.load_m64(jc.US_M64)
    _, m2_pads = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    gen_j = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    gj = gen_j.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in m2_pads:
        gj.step_game(p)
    print(f"milestone2 end ({len(m2_pads)}f): lv={sj.level}A{sj.area} st={sj.stars} act={sj.action:#x} at={sj.action_timer} pos={[round(x,1) for x in sj.pos]} rng={sj.rng:#06x} (IDX={IDX[sj.rng]}) sf={sj.save_flags:#x} thi={sj.course_stars[12]:#04x}")
    snap_m2 = jc.dump_mutable(gen_j, gj)

    # Check US V074+V075 (frames 91924..93181 = 1,257f) on US first to see exact Toad dialog frames!
    gu = jc.SM64GameGenerator.from_file(jc.US_ROM).create_game()
    su = jc.FastState(gu, jc.US)
    for p in us_pads[:91924]:
        gu.step_game(p)
    print(f"US @91924: lv={su.level}A{su.area} act={su.action:#x} at={su.action_timer} pos={[round(x,1) for x in su.pos]} rng={su.rng:#06x} (IDX={IDX[su.rng]})")
    us_v74_events = []
    for k in range(1257):
        pa = su.action; pd = su.dialog; pl = su.level; psf = su.save_flags
        gu.step_game(us_pads[91924+k])
        if su.dialog != pd or (pa == 0x20001306) != (su.action == 0x20001306) or su.level != pl or su.save_flags != psf:
            us_v74_events.append((k, pl, su.level, su.area, pd, su.dialog, pa, su.action, su.rng, [round(x,1) for x in su.pos]))
    print("US V074+V075 transitions:")
    for e in us_v74_events:
        print(f"  k={e[0]:4d} L{e[1]}->L{e[2]}A{e[3]} dlg:{e[4]:3d}->{e[5]:3d} act:{e[6]:#x}->{e[7]:#x} rng={e[8]:#06x} pos={e[9]}")

    # Replay US V074 (Toad) on JP from milestone2!
    jc.restore_mutable(gen_j, gj, snap_m2)
    PAD_A = jc.GamePad(0x8000, 0, 0)
    PAD_B = jc.GamePad(0x4000, 0, 0)
    PAD_N = jc.GamePad(0, 0, 0)
    # Check alignment: milestone2 at vs US at
    for off in (0, 1, 2, -1):
        jc.restore_mutable(gen_j, gj, snap_m2)
        pads_out = []
        if off < 0:
            for _ in range(-off): gj.step_game(PAD_N); pads_out.append(PAD_N)
            k = 0
        else:
            k = off
        toad_done = False
        star_done = False
        while k < 1265 and len(pads_out) < 1400:
            if not toad_done and sj.dialog >= 0:
                toad_done = True
                m = 0
                while (sj.dialog >= 0 or sj.action == 0x20001306) and m < 120:
                    p = (PAD_B if m%2==0 else PAD_A) if sj.dialog >= 0 else PAD_N
                    gj.step_game(p); pads_out.append(p); m += 1
                # Sync k to US Toad dialog end!
                # Find first event where US exited 0x20001306 after dialog
                us_toad_end = next(e[0] for e in us_v74_events if e[6] == 0x20001306 and e[7] != 0x20001306)
                k = us_toad_end
                continue
            p = us_pads[91924 + k]
            gj.step_game(p); pads_out.append(p); k += 1
            if sj.level == 13 and not star_done:
                star_done = True
                l13_f = len(pads_out)
                l13_r = sj.rng
            if sj.level == 6 and sj.area == 2 and sj.course_stars[12] == 0x02 and (sj.action & 0xFFFF) == 0x192d:
                print(f"  *** JP US-V074+V075 off={off:+d}: PASS!! total={len(pads_out)}f (US=1257f, delta={len(pads_out)-1257:+d}f!!) L13@{l13_f}f(r={l13_r:#06x}) exit_rng={sj.rng:#06x} (IDX={IDX[sj.rng]}) sf_toad={bool(sj.save_flags&0x02000000)} ***")
                break
        else:
            print(f"  JP US-V074+V075 off={off:+d}: end len={len(pads_out)} lv={sj.level}A{sj.area} act={sj.action:#x} toad={bool(sj.save_flags&0x02000000)} thi={sj.course_stars[12]:#04x} pos={[round(x,1) for x in sj.pos]} rng={sj.rng:#06x}")

if __name__ == "__main__":
    main()
