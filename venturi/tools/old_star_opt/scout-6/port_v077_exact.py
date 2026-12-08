#!/usr/bin/env python3
"""Inspect US 7310M V077 (THI:100c+S3) dialogs & port exact-RNG V077 to JP."""
import os, sys, json, struct
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc

US_START = 94300
US_END = 96895
A_BTN = 0x8000
B_BTN = 0x4000
PAD_N = jc.GamePad(0, 0, 0)
PAD_A = jc.GamePad(A_BTN, 0, 0)
PAD_B = jc.GamePad(B_BTN, 0, 0)
PAD_AB = jc.GamePad(A_BTN | B_BTN, 0, 0)

def pstr(p):
    return f"({p.button:#06x},{p.stick_x:4d},{p.stick_y:4d})"

def main():
    _, us_pads = jc.load_m64(jc.US_M64)
    v77_us = us_pads[US_START:US_END]
    print(f"Loaded US V077: {len(v77_us)}f ({US_START}..{US_END})")

    # 1. Inspect US V077 dialog windows
    gen_u = jc.SM64GameGenerator.from_file(jc.US_ROM)
    gu = gen_u.create_game()
    su = jc.FastState(gu, jc.US)
    for p in us_pads[:US_START]:
        gu.step_game(p)
    print(f"US start @ {US_START}: lv={su.level}A{su.area} act={su.action:#x} pos={[round(x,1) for x in su.pos]} rng={su.rng:#06x} thi={su.course_stars[12]:#04x} gt={su.gt}")

    us_events = []
    us_dlg_segments = []
    in_seg = False
    seg_start = None
    seg_id = None
    for k, p in enumerate(v77_us):
        prev_act = su.action
        prev_dlg = su.dialog
        prev_blk = su.in_blocking_dialog()
        gu.step_game(p)
        blk = su.in_blocking_dialog()
        dlg = su.dialog
        act = su.action
        if (blk != prev_blk) or (dlg != prev_dlg) or (prev_act == 0x20001306) != (act == 0x20001306) or (prev_act == 0x20001305) != (act == 0x20001305):
            us_events.append((k, prev_dlg, dlg, prev_blk, blk, prev_act, act, su.coins, su.rng, [round(x,1) for x in su.pos], p))
        active = (dlg >= 0) or blk or (act in (0x20001305, 0x20001306, 0x20001308))
        if active and not in_seg:
            in_seg = True
            seg_start = k
            seg_id = dlg
        elif active and in_seg and seg_id < 0 and dlg >= 0:
            seg_id = dlg
        elif not active and in_seg:
            in_seg = False
            us_dlg_segments.append((seg_start, k, seg_id, act, su.rng, su.coins, [round(x,1) for x in su.pos]))
    print("\n=== US V077 DIALOG/NPC TRANSITIONS ===")
    for e in us_events:
        k, pd, d, pb, b, pa, a, c, r, pos, pad = e
        print(f"k={k:4d} dlg:{pd:3d}->{d:3d} blk:{int(pb)}->{int(b)} act:{pa:#010x}->{a:#010x} c={c:3d} rng={r:#06x} pos={pos} pad={pstr(pad)}")
    print(f"US end @ {US_END}: lv={su.level}A{su.area} act={su.action:#x} pos={[round(x,1) for x in su.pos]} rng={su.rng:#06x} thi={su.course_stars[12]:#04x} gt={su.gt}")

    print("\n=== US DIALOG SEGMENTS ===")
    for s in us_dlg_segments:
        print(" ", s)

    # 2. Prepare JP start state at chain/v076 exit with rng=0x3f98
    gen_j = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    gj = gen_j.create_game()
    sj = jc.FastState(gj, jc.JP)
    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    for p in p76:
        gj.step_game(p)
    print(f"\nJP v076 end: lv={sj.level}A{sj.area} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} rng={sj.rng:#06x} thi={sj.course_stars[12]:#04x} gt={sj.gt}")
    jc.write_bytes(gj, jc.JP["gRandomSeed16"], struct.pack("<H", 0x3f98))
    jc.write_bytes(gj, jc.JP["gSaveBuffer"] + jc.SAVE_FILE_COURSE_STARS + 12, bytes([0x03]))
    print(f"After setting thi=0x03 & rng=0x3f98: thi={sj.course_stars[12]:#04x} rng={sj.rng:#06x}")
    snap0 = jc.dump_mutable(gen_j, gj)

    def run_jp(offsets, mash_modes, verbose=False):
        jc.restore_mutable(gen_j, gj, snap0)
        pads_out = []
        seg_idx = 0
        k = 0
        n = len(v77_us)
        while k < n and len(pads_out) < 3200:
            if seg_idx < len(us_dlg_segments) and k == us_dlg_segments[seg_idx][0]:
                s_start, s_end, s_id, us_exit_act, us_exit_rng, us_exit_c, us_exit_pos = us_dlg_segments[seg_idx]
                mode = mash_modes[seg_idx]
                off = offsets[seg_idx]
                # Step while dialog hasn't triggered yet (at most 10f)
                pre = 0
                while pre < 10 and not ((sj.dialog >= 0) or sj.in_blocking_dialog() or (sj.action in (0x20001305, 0x20001306, 0x20001308))):
                    p = v77_us[k + pre]
                    gj.step_game(p)
                    pads_out.append(p)
                    pre += 1
                if verbose:
                    print(f"  [JP seg {seg_idx} dlg={sj.dialog}] entered at jp_f={len(pads_out)} (pre={pre}) act={sj.action:#x} c={sj.coins} rng={sj.rng:#06x} pos={[round(x,1) for x in sj.pos]}")
                m_f = 0
                while m_f < 250:
                    active = (sj.dialog >= 0) or sj.in_blocking_dialog() or (sj.action in (0x20001305, 0x20001306, 0x20001308))
                    if not active:
                        break
                    if mode == "A_alt":
                        p = PAD_A if (m_f % 2 == 0) else PAD_N
                    elif mode == "A_alt1":
                        p = PAD_A if (m_f % 2 == 1) else PAD_N
                    elif mode == "AB_alt":
                        p = PAD_AB if (m_f % 2 == 0) else PAD_N
                    elif mode == "B_alt":
                        p = PAD_B if (m_f % 2 == 0) else PAD_N
                    else:
                        p = PAD_A if (m_f % 2 == 0) else PAD_N
                    gj.step_game(p)
                    pads_out.append(p)
                    m_f += 1
                if verbose:
                    print(f"  [JP seg {seg_idx}] exited after mash={m_f}f at jp_f={len(pads_out)} act={sj.action:#x} c={sj.coins} rng={sj.rng:#06x} pos={[round(x,1) for x in sj.pos]} (US exit act={us_exit_act:#x} rng={us_exit_rng:#06x} pos={us_exit_pos})")
                k = max(0, min(n, s_end + off))
                seg_idx += 1
                continue
            p = v77_us[k]
            gj.step_game(p)
            pads_out.append(p)
            k += 1
            if sj.level == 6 and sj.area == 2 and sj.course_stars[12] == 0x47 and (sj.action & 0xFFFF) == 0x192d:
                break
        return {
            "frames": len(pads_out),
            "lv": sj.level, "area": sj.area, "act": sj.action,
            "thi": sj.course_stars[12], "coins": sj.coins,
            "rng": sj.rng, "pos": [round(x,1) for x in sj.pos],
            "pads": pads_out,
        }

    n_seg = len(us_dlg_segments)
    if n_seg > 0:
        print(f"\n=== FIRST JP TEST ({n_seg} segments) ===")
        res = run_jp([0]*n_seg, ["A_alt"]*n_seg, verbose=True)
        print("Result:", {k: (hex(v) if k in ("act","thi","rng") else v) for k,v in res.items() if k != "pads"})
        # Also test offsets around 0 for each segment if not already 0x47!
        if res["thi"] != 0x47:
            print("\n=== SWEEPING OFFSETS ===")
            for o0 in range(-3, 4):
                for m0 in ("A_alt", "A_alt1"):
                    r = run_jp([o0] + [0]*(n_seg-1), [m0] + ["A_alt"]*(n_seg-1), verbose=False)
                    if r["coins"] >= 90 or r["thi"] >= 0x43:
                        print(f"  o0={o0:+d} m0={m0}: f={r['frames']} lv={r['lv']}A{r['area']} thi={r['thi']:#04x} c={r['coins']} rng={r['rng']:#06x} pos={r['pos']}")

if __name__ == "__main__":
    main()
