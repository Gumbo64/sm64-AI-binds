#!/usr/bin/env python3
"""JP 120-star post-SL WR slack auditor, V093/V094-V099 diagnostic & splice tool.

Pure Python/WASM diagnostic & controller-input splicing helper (NO standalone
searchers, ZERO RAM edits in any exported .m64, strictly preserves cf & 4 == 4).
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import multiprocessing as mp
import struct
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

VENTURI_TOOLS = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/tools")
if str(VENTURI_TOOLS) not in sys.path:
    sys.path.insert(0, str(VENTURI_TOOLS))

NOTES_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes")
JP_BASE = NOTES_DIR / "jp_v136_astra_cf4_120star_129176_268096vi.m64"
US_BASE = NOTES_DIR / "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
JP_BASE_SHA = "51816a6036644295df2febd5d9d4405b6ec984ac1ae156556fbd3a988451404f"

# Key JP v136 post-SL boundaries (completed input frames)
V093_LOAD = 120654
V093_SPAWN = 120698
V093_END = 122146
V094_LOAD = 122413
V095_LOAD = 123126
V096_LOAD = 123715
V097_LOAD = 124317
V097_END = 124681
V098_LOAD = 124951
V099_LOAD = 126574
JP_GRAND_STAR = 129176

# Known V093 faster donor cuts against jp_v136 (start, stop, src_start, src_stop)
V093_DONORS: Dict[str, Tuple[str, int, int, int, int]] = {
    "v61b_m4": ("ttc_100c_v61b_minus4f_114star_122383.m64", 121769, 122033, 121769 + 79, 122033 + 79 - 4),
    "g74a_m3": ("../claude_jp_v093_slot91_manip_v87/cand_g74a_m3f_ttc_rngoff3.m64", 121769, 122033, 121769 + 73, 122033 + 73 - 3),
    "m2f": ("../bits_ttc/ttc_100c_m2f_122385.m64", 121769, 122033, 121769 + 79, 122033 + 79 - 2),
    "v37_m1": ("v37_ttc_100c_s6_1f_122367.m64", 120698, 122033, 120698 + 335, 122033 + 335 - 1),
    "v17_m1": ("ttc_s6_100c_v17_minus1f_122898.m64", 121769, 122033, 121769 + 591, 122033 + 591 - 1),
    "v27_m1": ("ttc_s3_v27_minus1f_rngbreak.m64", 121769, 122033, 121769 + 399, 122033 + 399 - 1),
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pack_m64(header: bytes, body: bytes) -> bytes:
    if len(header) != 1024 or len(body) % 4 != 0:
        raise ValueError("Invalid header or body length")
    hdr = bytearray(header)
    n_inputs = len(body) // 4
    struct.pack_into("<I", hdr, 12, n_inputs * 2)
    struct.pack_into("<I", hdr, 24, n_inputs)
    return bytes(hdr) + body


def build_v093_donor_body(base_body: bytes, donor_name: str, notes_dir: Path = NOTES_DIR) -> Tuple[bytes, int]:
    rel_path, start, stop, src_start, src_stop = V093_DONORS[donor_name]
    donor_path = (notes_dir / rel_path).resolve()
    donor_body = donor_path.read_bytes()[1024:]
    part = donor_body[src_start * 4 : src_stop * 4]
    expected_gain = (stop - start) - (src_stop - src_start)
    if len(part) != 4 * (src_stop - src_start):
        raise ValueError(f"Short donor slice for {donor_name}: {donor_path}")
    body = base_body[: start * 4] + part + base_body[stop * 4 :]
    return body, expected_gain


def cmd_downstream_check(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    _, pads = cli.read_m64(str(JP_BASE))
    emu = cli.Emu("jp")
    st = emu.st

    checkpoints = [
        ("V094_load", V094_LOAD),
        ("V095_load", V095_LOAD),
        ("V096_load", V096_LOAD),
        ("V097_load", V097_LOAD),
        ("V097_end", V097_END),
    ]
    snaps: Dict[str, Tuple[int, object, int, int]] = {}
    cur = 0
    for name, f in checkpoints:
        while cur < f:
            emu.step(pads[cur])
            cur += 1
        snaps[name] = (f, emu.snapshot(), int(st.rng), int(st.gt))
        print(
            f"[REF] {name:10s} f={f} L{st.level}A{st.area} stars={st.stars} "
            f"rng=0x{st.rng:04x}(idx={idx.get(st.rng)}) gt={st.gt} cf={st.camera_selection_flags}"
        )

    dgts = [int(x) for x in args.dgts.split(",")]
    print("\n=== Diagnostic dgt invariance with EXACT reference RNG ===")
    for name, (f0, snap, rng0, gt0) in snaps.items():
        results = []
        for dgt in dgts:
            emu.restore(snap)
            ctypes.c_uint32.from_address(emu.b + emu.A["gGlobalTimer"]).value = (gt0 + dgt) & 0xFFFFFFFF
            ok_cf = True
            hit = None
            for i in range(f0, len(pads)):
                emu.step(pads[i])
                if not (st.camera_selection_flags & 4):
                    ok_cf = False
                if cli._is_grand_star(st):
                    hit = (i + 1) + dgt
                    break
            results.append(f"dgt={dgt:+d}:{'PASS@' + str(hit) if (hit and ok_cf) else 'FAIL(' + str(st.stars) + '*)'}")
        print(f"  {name:10s}: " + "  ".join(results))

    # Also check V097_end RNG invariance across 16 spread RNG seeds at dgt in {0,-1,-2,-3,-4}
    print("\n=== Diagnostic V097_end (V098 WMOTR + V099 BitS+B3) RNG x dgt invariance ===")
    f0, snap, rng0, gt0 = snaps["V097_end"]
    inv_idx = {v: k for k, v in idx.items()}
    sample_rngs = [inv_idx[(idx[rng0] + k * 4000) % 65114] for k in range(16)]
    for dgt in [0, -1, -2, -3, -4]:
        passed = 0
        for r in sample_rngs:
            emu.restore(snap)
            ctypes.c_uint32.from_address(emu.b + emu.A["gGlobalTimer"]).value = (gt0 + dgt) & 0xFFFFFFFF
            ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = r & 0xFFFF
            ok_cf = True
            hit = None
            for i in range(f0, len(pads)):
                emu.step(pads[i])
                if not (st.camera_selection_flags & 4):
                    ok_cf = False
                if cli._is_grand_star(st):
                    hit = i + 1
                    break
            if hit == JP_GRAND_STAR and ok_cf:
                passed += 1
        print(f"  V097_end dgt={dgt:+d}: {passed}/{len(sample_rngs)} PASS (cf4, exact rel={JP_GRAND_STAR - f0})")


def cmd_inspect_b3(args: argparse.Namespace) -> None:
    import venturi_cli as cli

    _, jp_pads = cli.read_m64(str(JP_BASE))
    _, us_pads = cli.read_m64(str(US_BASE))

    for rom, pads, f_start, f_end in [
        ("jp", jp_pads, 128710, 129177),
        ("us", us_pads, 128320, 128778),
    ]:
        emu = cli.Emu(rom)
        st = emu.st
        emu.run_to(pads, f_start)
        print(f"\n=== {rom.upper()} B3 tail f={f_start}..{f_end} ===")
        prev_act = None
        prev_dlg = None
        for f in range(f_start, min(f_end, len(pads))):
            pad = pads[f]
            emu.step(pad)
            act = int(st.action)
            dlg = int(cli.jc.read_i16(emu.b, emu.A["gDialogID"])) if "gDialogID" in emu.A else -1
            hit = cli._is_grand_star(st)
            if (
                act != prev_act
                or dlg != prev_dlg
                or hit
                or f in (f_start, f_start + 7, f_start + 160, f_start + 161, f_start + 162, f_start + 163, f_start + 164, f_start + 165)
            ):
                print(
                    f"  f={f+1:6d} rel={f+1-f_start:3d} act=0x{act:08x} dlg={dlg:3d} "
                    f"pos=({st.pos[0]:7.1f},{st.pos[1]:6.1f},{st.pos[2]:7.1f}) "
                    f"fv={st.fvel:5.1f} yaw={st.yaw:6d} btn=0x{pad[0]:04x} "
                    f"st=({pad[1]:4d},{pad[2]:4d}) gs={int(hit)}"
                )
                prev_act = act
                prev_dlg = dlg
            if hit:
                break


def cmd_probe_v093(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    assert sha256_bytes(base_raw) == JP_BASE_SHA
    base_body = base_raw[1024:]
    _, base_pads = cli.read_m64(str(JP_BASE))

    emu = cli.Emu("jp")
    st = emu.st
    emu.run_to(base_pads, V093_SPAWN)
    snap_spawn = emu.snapshot()

    # Reference V093 exit and V094 load
    for f in range(V093_SPAWN, V094_LOAD):
        emu.step(base_pads[f])
    ref_v094_rng = int(st.rng)
    ref_v094_idx = idx[ref_v094_rng]
    print(f"[REF] V094_load@{V094_LOAD}: rng=0x{ref_v094_rng:04x} idx={ref_v094_idx} gt={st.gt} cf={st.camera_selection_flags}")

    for name in V093_DONORS:
        body, gain = build_v093_donor_body(base_body, name)
        emu.restore(snap_spawn)
        cf_ok = True
        s113 = s114 = v93_exit = None
        v94_state = None
        stars = int(st.stars)
        for f in range(V093_SPAWN, V094_LOAD - gain + 10):
            b, sx, sy = struct.unpack_from(">Hbb", body, f * 4)
            emu.step((b, sx, sy))
            if not (st.camera_selection_flags & 4):
                cf_ok = False
            if st.stars != stars:
                stars = int(st.stars)
                if stars == 113:
                    s113 = f + 1
                elif stars == 114:
                    s114 = f + 1
            if v93_exit is None and stars == 114 and st.level == 6 and st.area == 2:
                v93_exit = (f + 1, int(st.rng), idx[int(st.rng)], int(st.gt))
            if f + 1 == V094_LOAD - gain:
                r = int(st.rng)
                di = (idx[r] - ref_v094_idx + 32557) % 65114 - 32557
                v94_state = (f + 1, int(st.level), int(st.stars), r, idx[r], di, int(st.gt))
        print(
            f"  {name:8s} gain=-{gain}f cf4={cf_ok} s113={s113} s114={s114} "
            f"v93_exit={v93_exit} v94_load={v94_state}"
        )


def cmd_export_donor(args: argparse.Namespace) -> None:
    base_raw = JP_BASE.read_bytes()
    if sha256_bytes(base_raw) != JP_BASE_SHA:
        raise ValueError("JP_BASE SHA mismatch")
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(pack_m64(base_raw[:1024], body))
    print(f"Wrote {out} (donor={args.donor}, gain=-{gain}f, frames={len(body)//4})")


def cmd_trace_rng_postwdw(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    inv_idx = {v: k for k, v in idx.items()}
    base_raw = JP_BASE.read_bytes()
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]

    v94_load = V094_LOAD - gain
    ref_v94_idx = 22282  # 0x953f

    emu = cli.Emu("jp")
    st = emu.st
    start_f = 111748  # V084 WDW:100c exit (L6A2)
    emu.run_to(pads, start_f)

    # 1. Record per-visit boundaries and non-mod-4 RNG call frames
    visits = [
        ("V085_WDW_S2", 111999),
        ("V086_RR_100c", 113276),
        ("V087_RR_S2", 115674),
        ("V088_RR_S5", 116732),
        ("V089_RR_S4", 117410),
        ("V090_RR_S1", 118178),
        ("V091_RR_S3", 119035),
        ("V092_TTC_S3", 120075),
        ("V093_TTC_100c", 120654),
    ]
    snaps: Dict[str, Tuple[int, object, int]] = {}
    non_mod4_by_visit: Dict[str, List[Tuple[int, int, int, int]]] = {}
    cur_v = "V084_hub"
    v_ptr = 0
    prev_idx = idx[int(st.rng)]

    for f in range(start_f, v94_load):
        while v_ptr < len(visits) and f == visits[v_ptr][1]:
            cur_v = visits[v_ptr][0]
            snaps[cur_v] = (f, emu.snapshot(), int(st.rng))
            v_ptr += 1
        emu.step(pads[f])
        cur_idx = idx[int(st.rng)]
        dr = (cur_idx - prev_idx) % 65114
        if dr % 4 != 0:
            non_mod4_by_visit.setdefault(cur_v, []).append((f + 1, dr, int(st.level), int(st.action)))
        prev_idx = cur_idx

    end_rng = int(st.rng)
    end_idx = idx[end_rng]
    need_shift = (ref_v94_idx - end_idx + 32557) % 65114 - 32557
    print(f"Donor {args.donor} (-{gain}f): V094_load@{v94_load} rng=0x{end_rng:04x}(idx={end_idx}), need_shift={need_shift:+d}")
    print("\n=== Non-mod-4 RNG call frames per visit (V085..V093) ===")
    for name, _ in visits:
        rows = non_mod4_by_visit.get(name, [])
        sample = [(r[0], r[1]) for r in rows[:8]]
        print(f"  {name:14s}: {len(rows):4d} frames (first 8: {sample})")

    print(f"\n=== Diagnostic invariance of shifting entry RNG by need_shift={need_shift:+d} (and +4k) ===")
    for name, _ in visits:
        f0, snap, rng0 = snaps[name]
        i0 = idx[rng0]
        hits = []
        for k in (-4, -2, -1, 0, 1, 2, 4):
            delta = need_shift + 4 * k
            new_r = inv_idx[(i0 + delta) % 65114]
            emu.restore(snap)
            ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = new_r
            ok_cf = True
            for f in range(f0, v94_load):
                emu.step(pads[f])
                if not (st.camera_selection_flags & 4):
                    ok_cf = False
            if int(st.stars) == 114 and int(st.level) == 14 and ok_cf:
                actual_di = (idx[int(st.rng)] - ref_v94_idx + 32557) % 65114 - 32557
                hits.append(f"k={k:+d}->di={actual_di:+d}")
            else:
                hits.append(f"k={k:+d}->FAIL({st.stars}*)")
        print(f"  {name:14s}: " + " ".join(hits))


def cmd_inspect_v093_tail(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    inv_idx = {v: k for k, v in idx.items()}
    base_raw = JP_BASE.read_bytes()
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]

    emu = cli.Emu("jp")
    st = emu.st
    f0 = 121765
    v94_load = V094_LOAD - gain
    emu.run_to(pads, f0)
    prev_idx = idx[int(st.rng)]
    print(f"=== {args.donor} (-{gain}f) V093 tail f={f0}..{122035 - gain} ===")
    snap_pre_star = None
    for f in range(f0, 122035 - gain):
        pad = pads[f]
        emu.step(pad)
        cur_idx = idx[int(st.rng)]
        dr = (cur_idx - prev_idx) % 65114
        prev_idx = cur_idx
        if f + 1 == 121980 - gain:
            snap_pre_star = (f + 1, emu.snapshot(), int(st.rng))
        if dr >= 4 or (f + 1) >= 121950 - gain or int(st.stars) >= 113 and (f + 1) <= 121910:
            print(
                f"  f={f+1:6d} L{st.level}A{st.area} *={st.stars} c={st.coins:3d} "
                f"act=0x{st.action:08x} fv={st.fvel:5.1f} pos=({st.pos[0]:6.1f},{st.pos[1]:6.1f},{st.pos[2]:6.1f}) "
                f"btn=0x{pad[0]:04x} st=({pad[1]:4d},{pad[2]:4d}) dr={dr:2d} rng=0x{st.rng:04x}"
            )

    # Check if shifting RNG right before Star 114 grab scrambles V094_load RNG!
    if snap_pre_star is not None:
        fs, snap, r0 = snap_pre_star
        i0 = idx[r0]
        print(f"\n=== Diagnostic: RNG poke at f={fs} (pre-S114) -> V094_load@{v94_load} (target idx=22282) ===")
        for d in (-8, -4, -2, -1, 0, 1, 2, 4, 8, 12, 16):
            emu.restore(snap)
            ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = inv_idx[(i0 + d) % 65114]
            for f in range(fs, v94_load):
                emu.step(pads[f])
            out_i = idx[int(st.rng)]
            di = (out_i - 22282 + 32557) % 65114 - 32557
            print(f"  poke {d:+3d} -> stars={st.stars} L{st.level}A{st.area} V094_idx={out_i} (di={di:+5d}, mod4={di%4})")


def cmd_debug_v093_scramble(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    inv_idx = {v: k for k, v in idx.items()}
    base_raw = JP_BASE.read_bytes()
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
    v94_load = V094_LOAD - gain

    emu = cli.Emu("jp")
    st = emu.st
    emu.run_to(pads, 121790)
    print(f"=== {args.donor} f=121790..121910 (100c spawn -> S113 grab) ===")
    prev_act = None
    for f in range(121790, 121910):
        emu.step(pads[f])
        if int(st.action) != prev_act or f in (121792, 121793, 121899, 121900, 121901):
            print(
                f"  f={f+1:6d} *={st.stars} c={st.coins:3d} act=0x{st.action:08x} "
                f"pos=({st.pos[0]:6.1f},{st.pos[1]:6.1f},{st.pos[2]:6.1f}) fv={st.fvel:5.1f} rng=0x{st.rng:04x}"
            )
            prev_act = int(st.action)

    # Now trace poke +0 vs poke -4 at 121976
    emu.run_to(pads, 121976)
    snap = emu.snapshot()
    r0 = int(st.rng)
    i0 = idx[r0]
    traces = {}
    for d in (0, -4, 4, 8):
        emu.restore(snap)
        ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = inv_idx[(i0 + d) % 65114]
        rows = []
        for f in range(121976, v94_load + 5):
            emu.step(pads[f])
            rows.append((f + 1, int(st.level), int(st.area), int(st.stars), int(st.action), round(st.pos[0], 1), round(st.pos[1], 1), round(st.pos[2], 1), int(st.rng)))
        traces[d] = rows
    for d in (-4, 4, 8):
        print(f"\n=== First state divergence (ignoring rng) for poke {d:+d} vs +0 ===")
        for a, b in zip(traces[0], traces[d]):
            if a[:8] != b[:8]:
                print(f"  f={a[0]}: base={a[1:8]} vs poke={b[1:8]}")
                break
        print(f"  end@{v94_load}: base={traces[0][-6]} vs poke={traces[d][-6]}")
        for row in traces[d][-6:]:
            print(f"    poke tail: {row}")


def cmd_probe_s114_finish(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]

    # S114 grab frame in this donor: 122033 - gain (e.g. 122029 for v61b_m4)
    # After stepping pads[grab_f - 2] (f=122028), Mario is in ACT_IDLE (0x0c400201)!
    # So pads[grab_f - 1] (f=122029) is the FIRST controllable frame in ACT_IDLE!
    grab_f = 122033 - gain
    act_pad_idx = grab_f - 1  # 0-indexed pad index where Mario starts in ACT_IDLE
    v94_load = V094_LOAD - gain
    ref_v94_idx = 22282  # 0x953f

    emu = cli.Emu("jp")
    st = emu.st
    emu.run_to(pads, act_pad_idx)
    snap_idle = emu.snapshot()
    print(
        f"=== Probing S114 finish on {args.donor} (-{gain}f) from ACT_IDLE at pad={act_pad_idx} "
        f"(act=0x{st.action:08x}, stars={st.stars}, rng=0x{st.rng:04x}) ==="
    )

    pre_pads = [
        ("neutral", (0x0000, 0, 0)),
        ("stick_e32", (0x0000, 32, 0)),
        ("stick_w32", (0x0000, -32, 0)),
        ("stick_n32", (0x0000, 0, 32)),
        ("stick_s32", (0x0000, 0, -32)),
        ("stick_e64", (0x0000, 64, 0)),
        ("stick_w64", (0x0000, -64, 0)),
        ("stick_n64", (0x0000, 0, 64)),
        ("stick_s64", (0x0000, 0, -64)),
        ("stick_e127", (0x0000, 127, 0)),
        ("stick_w128", (0x0000, -128, 0)),
        ("stick_n127", (0x0000, 0, 127)),
        ("stick_s128", (0x0000, 0, -128)),
        ("stick_se104", (0x0000, 104, -18)),
        ("btn_b", (0x4000, 0, 0)),
        ("btn_z", (0x2000, 0, 0)),
        ("btn_a", (0x8000, 0, 0)),
        ("btn_a_e64", (0x8000, 64, 0)),
        ("btn_a_n64", (0x8000, 0, 64)),
        ("btn_a_s64", (0x8000, 0, -64)),
        ("btn_a_w64", (0x8000, -64, 0)),
        ("btn_b_e127", (0x4000, 127, 0)),
        ("btn_b_w128", (0x4000, -128, 0)),
        ("btn_z_e127", (0x2000, 127, 0)),
        ("btn_z_a", (0xa000, 0, 0)),
        ("cam_cu", (0x0008, 0, 0)),
        ("cam_cd", (0x0004, 0, 0)),
        ("cam_cl", (0x0002, 0, 0)),
        ("cam_cr", (0x0001, 0, 0)),
        ("cam_r", (0x0010, 0, 0)),
    ]

    grab_pad = pads[act_pad_idx]
    post_pads = pads[act_pad_idx + 1 : v94_load]

    for delay in range(0, gain):  # net gain = gain - delay >= 1f!
        net_gain = gain - delay
        if delay == 0:
            # Replace grab_pad itself!
            seqs = [([p1], n1) for n1, p1 in pre_pads]
            need_grab = False
        elif delay == 1:
            # 1 extra frame in ACT_IDLE, then grab_pad (or jump)
            seqs = [([p1, grab_pad], f"{n1}+grab") for n1, p1 in pre_pads]
            # Also try p1 + btn_a / stick_e127
            seqs += [([p1, (0x8000, 0, 0)], f"{n1}+A") for n1, p1 in pre_pads]
            seqs += [([p1, (0x8000, 127, -32)], f"{n1}+Ase") for n1, p1 in pre_pads]
            need_grab = False
        elif delay == 2:
            subset = pre_pads[:18]
            seqs = [([p1, p2, grab_pad], f"{n1}+{n2}+grab") for n1, p1 in subset for n2, p2 in subset]
            need_grab = False
        else:
            subset = pre_pads[:10]
            seqs = [
                ([p1, p2, p3, grab_pad], f"{n1}+{n2}+{n3}+grab")
                for n1, p1 in subset
                for n2, p2 in subset
                for n3, p3 in subset
            ]
            need_grab = False

        tested = 0
        got_114 = 0
        passed_l14 = 0
        distinct_di = set()
        mod4_hits = []
        for seq, label in seqs:
            tested += 1
            emu.restore(snap_idle)
            ok_cf = True
            for p in seq:
                emu.step(p)
                if not (st.camera_selection_flags & 4):
                    ok_cf = False
            if not ok_cf or int(st.stars) != 114:
                continue
            got_114 += 1
            for p in post_pads:
                emu.step(p)
                if not (st.camera_selection_flags & 4):
                    ok_cf = False
                    break
            if not ok_cf:
                continue
            if int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2:
                passed_l14 += 1
                r = int(st.rng)
                di = (idx[r] - ref_v94_idx + 32557) % 65114 - 32557
                distinct_di.add(di)
                if di % 4 == 0 and -80 <= di <= 80:
                    mod4_hits.append((di, r, label))
                if di == 0:
                    print(f"  [EXACT HIT!!] delay={delay} (net=-{net_gain}f) {label} -> rng=0x{r:04x} (di=0)")
        mod4_hits.sort(key=lambda x: abs(x[0]))
        print(
            f"  delay={delay} (net=-{net_gain}f -> {JP_GRAND_STAR - net_gain}): "
            f"tested={tested} got114={got_114} L14A2_ok={passed_l14} uniq_di={len(distinct_di)} "
            f"sample_di={sorted(distinct_di, key=abs)[:10]} "
            f"mod4_near={[(h[0], hex(h[1]), h[2]) for h in mod4_hits[:8]]}"
        )


def cmd_probe_s113_finish(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
    v94_load = V094_LOAD - gain
    ref_v94_idx = 22282  # 0x953f

    emu = cli.Emu("jp")
    st = emu.st

    # First print pads[121894..121904]
    emu.run_to(pads, 121894)
    snap_894 = emu.snapshot()
    print(f"=== {args.donor} (-{gain}f) pads[121894..121903] ===")
    for f in range(121894, 121903):
        p = pads[f]
        emu.step(p)
        print(
            f"  pad[{f}]->f={f+1} *={st.stars} act=0x{st.action:08x} fv={st.fvel:5.1f} "
            f"pos=({st.pos[0]:6.1f},{st.pos[1]:6.1f},{st.pos[2]:6.1f}) pad={p} rng=0x{st.rng:04x}"
        )

    emu.restore(snap_894)
    emu.step(pads[121894])
    emu.step(pads[121895])
    snap_896 = emu.snapshot()

    emu2 = cli.Emu("jp")
    emu2.run_to(pads, 121765)
    snap_765 = emu2.snapshot()

    test_pads = [
        ("n", (0x0000, 0, 0)),
        ("e32", (0x0000, 32, 0)),
        ("w32", (0x0000, -32, 0)),
        ("n32", (0x0000, 0, 32)),
        ("s32", (0x0000, 0, -32)),
        ("e80", (0x0000, 80, 0)),
        ("w80", (0x0000, -80, 0)),
        ("n80", (0x0000, 0, 80)),
        ("s80", (0x0000, 0, -80)),
        ("e127", (0x0000, 127, 0)),
        ("w128", (0x0000, -128, 0)),
        ("n127", (0x0000, 0, 127)),
        ("s128", (0x0000, 0, -128)),
        ("B", (0x4000, 0, 0)),
        ("Z", (0x2000, 0, 0)),
        ("A", (0x8000, 0, 0)),
        ("Ae80", (0x8000, 80, 0)),
        ("Aw80", (0x8000, -80, 0)),
        ("An80", (0x8000, 0, 80)),
        ("As80", (0x8000, 0, -80)),
        ("Be80", (0x4000, 80, 0)),
        ("Ze80", (0x2000, 80, 0)),
        ("ZA", (0xa000, 0, 0)),
        ("CU", (0x0008, 0, 0)),
        ("CD", (0x0004, 0, 0)),
        ("CL", (0x0002, 0, 0)),
        ("CR", (0x0001, 0, 0)),
        ("R", (0x0010, 0, 0)),
    ]

    # Part A: Single-frame 0f perturbations on EVERY frame [121765..121793] and [121896..121900]
    print(f"\n=== Part A: 0f single-frame sweep on [121765..121793] & [121896..121900] (net=-{gain}f) ===")
    part_a_hits = []
    part_a_di = set()
    cur_emu = cli.Emu("jp")
    cur_emu.restore(snap_765)
    for pf in list(range(121765, 121794)) + list(range(121896, 121901)):
        while cur_emu.frame < pf:
            cur_emu.step(pads[cur_emu.frame])
        snap_pf = cur_emu.snapshot()
        orig = pads[pf]
        for label, cand in test_pads:
            if cand == orig:
                continue
            cur_emu.restore(snap_pf)
            cur_emu.step(cand)
            ok_cf = bool(cur_emu.st.camera_selection_flags & 4)
            for f in range(pf + 1, v94_load):
                cur_emu.step(pads[f])
                if not (cur_emu.st.camera_selection_flags & 4):
                    ok_cf = False
                    break
            if ok_cf and int(cur_emu.st.stars) == 114 and int(cur_emu.st.level) == 14 and int(cur_emu.st.area) == 2:
                r = int(cur_emu.st.rng)
                di = (idx[r] - ref_v94_idx + 32557) % 65114 - 32557
                part_a_di.add(di)
                if di % 4 == 0 and abs(di) <= 120:
                    part_a_hits.append((abs(di), di, pf, label, r))
                if di == 0:
                    print(f"  [0F EXACT HIT!!] pf={pf} {label} -> rng=0x{r:04x} (di=0, net=-{gain}f!)")
        cur_emu.restore(snap_pf)
    part_a_hits.sort()
    print(f"  Part A uniq_di={len(part_a_di)} sample_di={sorted(part_a_di, key=abs)[:15]}")
    print(f"  Part A mod4 hits ({len(part_a_hits)}): {[(h[1], h[2], h[3], hex(h[4])) for h in part_a_hits[:12]]}")

    # Part B: Insert delay=1..gain-1 frames right at pad 121897 (after landing at f=121897!)
    print(f"\n=== Part B: Insert delay=1..{gain-1} frames at pad 121897 (before S113 jump) ===")
    emu.restore(snap_896)
    emu.step(pads[121896])
    snap_897 = emu.snapshot()
    tail_from_897 = pads[121897:v94_load]
    for delay in range(1, gain):
        net_gain = gain - delay
        if delay == 1:
            seqs = [([p1], n1) for n1, p1 in test_pads]
        elif delay == 2:
            sub = test_pads[:18]
            seqs = [([p1, p2], f"{n1}+{n2}") for n1, p1 in sub for n2, p2 in sub]
        else:
            sub = test_pads[:10]
            seqs = [([p1, p2, p3], f"{n1}+{n2}+{n3}") for n1, p1 in sub for n2, p2 in sub for n3, p3 in sub]
        got114 = 0
        l14_ok = 0
        uniq_di = set()
        mod4_hits = []
        for seq, label in seqs:
            emu.restore(snap_897)
            ok_cf = True
            for p in seq:
                emu.step(p)
                if not (st.camera_selection_flags & 4):
                    ok_cf = False
            if not ok_cf:
                continue
            for p in tail_from_897:
                emu.step(p)
                if not (st.camera_selection_flags & 4):
                    ok_cf = False
                    break
            if not ok_cf:
                continue
            if int(st.stars) == 114:
                got114 += 1
                if int(st.level) == 14 and int(st.area) == 2:
                    l14_ok += 1
                    r = int(st.rng)
                    di = (idx[r] - ref_v94_idx + 32557) % 65114 - 32557
                    uniq_di.add(di)
                    if di % 4 == 0 and abs(di) <= 120:
                        mod4_hits.append((abs(di), di, r, label))
                    if di == 0:
                        print(f"  [EXACT HIT!!] delay={delay} (net=-{net_gain}f) {label} -> rng=0x{r:04x}")
        mod4_hits.sort()
        print(
            f"  delay={delay} (net=-{net_gain}f -> {JP_GRAND_STAR - net_gain}): "
            f"tested={len(seqs)} got114={got114} L14A2_ok={l14_ok} uniq_di={len(uniq_di)} "
            f"sample_di={sorted(uniq_di, key=abs)[:12]} "
            f"mod4_near={[(h[1], hex(h[2]), h[3]) for h in mod4_hits[:10]]}"
        )


def cmd_scan_v093_pokes(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    inv_idx = {v: k for k, v in idx.items()}
    base_raw = JP_BASE.read_bytes()
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
    v94_load = V094_LOAD - gain
    ref_v94_idx = 22282  # 0x953f

    emu = cli.Emu("jp")
    st = emu.st

    # 1) Check how early in V093 we can poke RNG by +4 and still reach 114* L14A2!
    print(f"=== {args.donor} (-{gain}f): Earliest RNG-safe point in V093 (poke +4) ===")
    for f_test in range(120700, 121950, 50):
        emu.run_to(pads, f_test)
        snap = emu.snapshot()
        i0 = idx[int(st.rng)]
        ok_cnt = 0
        for d in (4, 8, -4, 12):
            emu.restore(snap)
            ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = inv_idx[(i0 + d) % 65114]
            for f in range(f_test, v94_load):
                emu.step(pads[f])
            if int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2 and (st.camera_selection_flags & 4):
                ok_cnt += 1
        emu.restore(snap)
        if ok_cnt > 0:
            print(f"  f={f_test}: {ok_cnt}/4 pokes survive to 114* L14A2 (act=0x{st.action:08x} c={st.coins} pos=({st.pos[0]:.0f},{st.pos[1]:.0f},{st.pos[2]:.0f}))")

    # 2) At f=121976, scan ALL pokes d in range(-40, 124, 4) (multiples of 4!) -> which hit di % 4 == 0 and |di| <= 32?
    emu.run_to(pads, 121976)
    snap = emu.snapshot()
    i0 = idx[int(st.rng)]
    good = []
    for d in range(-40, 200, 4):
        emu.restore(snap)
        ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = inv_idx[(i0 + d) % 65114]
        for f in range(121976, v94_load):
            emu.step(pads[f])
        if int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2 and (st.camera_selection_flags & 4):
            di = (idx[int(st.rng)] - ref_v94_idx + 32557) % 65114 - 32557
            if di % 4 == 0 and -32 <= di <= 32:
                good.append((d, di, hex(int(st.rng))))
    print(f"\n=== Multiples-of-4 pokes at f=121976 hitting L14A2 & di%4==0 & |di|<=32 ===")
    print(" ", good)


def cmd_probe_100c_land(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
    v94_load = V094_LOAD - gain
    ref_v94_idx = 22282  # 0x953f

    emu = cli.Emu("jp")
    st = emu.st
    emu.run_to(pads, 121790)
    prev_i = idx[int(st.rng)]
    print(f"=== {args.donor} (-{gain}f): frames 121791..121905 (action/pos/dr) ===")
    snaps = {}
    for f in range(121790, 121905):
        if f >= 121860:
            snaps[f] = emu.snapshot()
        p = pads[f]
        emu.step(p)
        ci = idx[int(st.rng)]
        dr = (ci - prev_i) % 65114
        prev_i = ci
        if f >= 121870 or f < 121805 or dr not in (0, 12, 16, 20, 24):
            print(
                f"  pad[{f}]->f={f+1} *={st.stars} c={st.coins} act=0x{st.action:08x} "
                f"fv={st.fvel:5.1f} pos=({st.pos[0]:6.1f},{st.pos[1]:7.1f},{st.pos[2]:6.1f}) "
                f"pad={p} dr={dr:3d} rng=0x{st.rng:04x}"
            )

    # Check single-frame edits across [121860..121902] with rich buttons/sticks (including B, Z, A, neutral, full sticks)
    cands = [
        ("n", (0x0000, 0, 0)),
        ("A", (0x8000, 0, 0)),
        ("B", (0x4000, 0, 0)),
        ("Z", (0x2000, 0, 0)),
        ("ZA", (0xa000, 0, 0)),
        ("ZB", (0x6000, 0, 0)),
        ("AB", (0xc000, 0, 0)),
        ("e127", (0x0000, 127, 0)),
        ("w128", (0x0000, -128, 0)),
        ("n127", (0x0000, 0, 127)),
        ("s128", (0x0000, 0, -128)),
        ("ne90", (0x0000, 90, 90)),
        ("nw90", (0x0000, -90, 90)),
        ("se90", (0x0000, 90, -90)),
        ("sw90", (0x0000, -90, -90)),
        ("Ae127", (0x8000, 127, 0)),
        ("Aw128", (0x8000, -128, 0)),
        ("An127", (0x8000, 0, 127)),
        ("As128", (0x8000, 0, -128)),
        ("Be127", (0x4000, 127, 0)),
        ("Bw128", (0x4000, -128, 0)),
        ("Bn127", (0x4000, 0, 127)),
        ("Bs128", (0x4000, 0, -128)),
        ("Ze127", (0x2000, 127, 0)),
        ("Zw128", (0x2000, -128, 0)),
        ("Zn127", (0x2000, 0, 127)),
        ("Zs128", (0x2000, 0, -128)),
        ("ZBe127", (0x6000, 127, 0)),
        ("ZBw128", (0x6000, -128, 0)),
        ("ZAn127", (0xa000, 0, 127)),
    ]

    print(f"\n=== 1-frame edits on [121860..121902] tracking RNG@121976 AND V094_load@{v94_load} ===")
    emu.restore(snaps[121860])
    for f in range(121860, 121976):
        emu.step(pads[f])
    base_976_idx = idx[int(st.rng)]

    rng_shifts_976 = []
    l14_hits = []
    for pf in range(121860, 121903):
        snap_pf = snaps[pf]
        orig = pads[pf]
        for label, cand in cands:
            if cand == orig:
                continue
            emu.restore(snap_pf)
            emu.step(cand)
            ok_cf = bool(st.camera_selection_flags & 4)
            r976 = None
            for f in range(pf + 1, v94_load):
                emu.step(pads[f])
                if not (st.camera_selection_flags & 4):
                    ok_cf = False
                    break
                if f + 1 == 121976:
                    r976 = int(st.rng)
            if not ok_cf:
                continue
            d976 = ((idx[r976] - base_976_idx + 32557) % 65114 - 32557) if r976 is not None else None
            if d976 not in (None, 0) and int(st.stars) == 114:
                rng_shifts_976.append((pf, label, d976, int(st.level), int(st.area), (idx[int(st.rng)] - ref_v94_idx + 32557) % 65114 - 32557))
            if int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2:
                di = (idx[int(st.rng)] - ref_v94_idx + 32557) % 65114 - 32557
                if di != ((idx[int(st.rng)] - ref_v94_idx + 32557) % 65114 - 32557) or d976 != 0:
                    l14_hits.append((di, d976, pf, label, hex(int(st.rng))))
    print(f"  114* with d976!=0: {len(rng_shifts_976)} (first 20: {rng_shifts_976[:20]})")
    print(f"  L14A2 with d976!=0: {len(l14_hits)} (first 20: {l14_hits[:20]})")


def cmd_diag_v093_levers(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    inv_idx = {v: k for k, v in idx.items()}
    base_raw = JP_BASE.read_bytes()
    body, gain = build_v093_donor_body(base_raw[1024:], args.donor)
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
    v94_load = V094_LOAD - gain
    ref_v94_idx = 22282  # 0x953f

    emu = cli.Emu("jp")
    st = emu.st

    # 1) Check ALL single-frame inputs in [121765..121794] & [121893..121902] that change rng@121905 AT ALL!
    emu.run_to(pads, 121765)
    snap_765 = emu.snapshot()
    for f in range(121765, 121905):
        emu.step(pads[f])
    base_905_idx = idx[int(st.rng)]
    print(f"=== {args.donor} (-{gain}f): base rng@121905 = 0x{st.rng:04x} (idx={base_905_idx}), stars={st.stars} ===")

    cands = [
        ("n", (0x0000, 0, 0)),
        ("A", (0x8000, 0, 0)),
        ("B", (0x4000, 0, 0)),
        ("Z", (0x2000, 0, 0)),
        ("ZA", (0xa000, 0, 0)),
        ("ZB", (0x6000, 0, 0)),
        ("e127", (0x0000, 127, 0)),
        ("w128", (0x0000, -128, 0)),
        ("n127", (0x0000, 0, 127)),
        ("s128", (0x0000, 0, -128)),
        ("Ae127", (0x8000, 127, 0)),
        ("Aw128", (0x8000, -128, 0)),
        ("An127", (0x8000, 0, 127)),
        ("As128", (0x8000, 0, -128)),
        ("Be127", (0x4000, 127, 0)),
        ("Bw128", (0x4000, -128, 0)),
        ("Bn127", (0x4000, 0, 127)),
        ("Bs128", (0x4000, 0, -128)),
        ("Ze127", (0x2000, 127, 0)),
        ("Zw128", (0x2000, -128, 0)),
        ("Zn127", (0x2000, 0, 127)),
        ("Zs128", (0x2000, 0, -128)),
        ("CU", (0x0008, 0, 0)),
        ("CD", (0x0004, 0, 0)),
        ("CL", (0x0002, 0, 0)),
        ("CR", (0x0001, 0, 0)),
    ]

    emu.restore(snap_765)
    found_shifts = []
    for pf in list(range(121765, 121794)) + list(range(121893, 121902)):
        while emu.frame < pf:
            emu.step(pads[emu.frame])
        snap_pf = emu.snapshot()
        for label, cand in cands:
            if cand == pads[pf]:
                continue
            emu.restore(snap_pf)
            emu.step(cand)
            for f in range(pf + 1, 121905):
                emu.step(pads[f])
            d905 = (idx[int(st.rng)] - base_905_idx + 32557) % 65114 - 32557
            if d905 != 0:
                found_shifts.append((pf, label, d905, int(st.stars), int(st.coins), hex(int(st.action))))
        emu.restore(snap_pf)

    # Summarize by frame
    by_pf: Dict[int, List] = {}
    for row in found_shifts:
        by_pf.setdefault(row[0], []).append(row[1:])
    print(f"Frames with ANY rng@121905 shift ({len(by_pf)} frames, {len(found_shifts)} total):")
    for pf in sorted(by_pf):
        s113 = [r for r in by_pf[pf] if r[2] == 113]
        print(f"  pf={pf}: total={len(by_pf[pf])} (still_113*={len(s113)}) sample={by_pf[pf][:4]}")

    # 2) Also check ALL pokes d in range(-64, 65) at f=121900 (just before S113) -> L14A2 & di%4==0 & |di|<=28
    emu.restore(snap_765)
    emu.run_to(pads, 121900)
    snap_900 = emu.snapshot()
    i0 = idx[int(st.rng)]
    good_900 = []
    for d in range(-64, 65):
        emu.restore(snap_900)
        ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = inv_idx[(i0 + d) % 65114]
        for f in range(121900, v94_load):
            emu.step(pads[f])
        if int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2 and (st.camera_selection_flags & 4):
            di = (idx[int(st.rng)] - ref_v94_idx + 32557) % 65114 - 32557
            if di % 4 == 0 and -28 <= di <= 28:
                good_900.append((d, di, hex(int(st.rng))))
    print(f"\n=== Pokes d in [-64..+64] at f=121900 hitting L14A2 & di%4==0 & |di|<=28 ({len(good_900)}) ===")
    print(" ", good_900)


def cmd_solve_v093_wr(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    ref_v94_idx = 22282  # 0x953f

    # Step 1: Check all quick 1-frame hits from diag-v093-levers straight to V094_load
    print("=== Step 1: Testing quick 1-frame still_113* hits to V094_load ===")
    quick_tests = [
        ("v61b_m4", 121784, (0x8000, 0, 0)),
        ("g74a_m3", 121783, (0x8000, 0, 0)),
        ("g74a_m3", 121783, (0x0000, 127, 0)),
        ("g74a_m3", 121784, (0x0000, 0, 0)),
        ("m2f", 121784, (0x8000, 0, 0)),
        ("v37_m1", 121791, (0x4000, 0, 0)),
        ("v37_m1", 121792, (0x4000, 0, 0)),
        ("v37_m1", 121895, (0x2000, 0, 0)),
        ("v37_m1", 121896, (0x2000, 0, 0)),
    ]
    emu = cli.Emu("jp")
    st = emu.st
    for dname, pf, cand in quick_tests:
        body, gain = build_v093_donor_body(base_raw[1024:], dname)
        pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
        v94_load = V094_LOAD - gain
        emu = cli.Emu("jp")
        st = emu.st
        emu.run_to(pads, pf)
        emu.step(cand)
        ok_cf = bool(st.camera_selection_flags & 4)
        l14_at = None
        for f in range(pf + 1, v94_load + 6):
            emu.step(pads[f])
            if not (st.camera_selection_flags & 4):
                ok_cf = False
            if l14_at is None and int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2:
                r = int(st.rng)
                di = (idx[r] - ref_v94_idx + 32557) % 65114 - 32557
                l14_at = (f + 1, V094_LOAD - (f + 1), hex(r), di, di % 4)
        print(f"  {dname:8s} pf={pf} cand={cand} cf4={ok_cf} end_stars={st.stars} L14A2={l14_at}")

    # Step 2: Inspect B air-kick at pf=121786..121792 on v61b_m4 & g74a_m3 & m2f,
    # plus dust-producing actions at f=121895..121902 (crouch-slide / walkdust / dive-slide + jump into S113!)
    print("\n=== Step 2: Inspecting post-100c landing + dust + jump re-aim on v61b_m4 & g74a_m3 ===")
    for dname in ("v61b_m4", "g74a_m3", "m2f"):
        body, gain = build_v093_donor_body(base_raw[1024:], dname)
        pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
        v94_load = V094_LOAD - gain
        emu = cli.Emu("jp")
        st = emu.st
        emu.run_to(pads, 121785)
        snap_785 = emu.snapshot()

        # Check B air-kick on 121786..121792: where does Mario land at f=121895..121899, and what is rng vs base?
        emu.restore(snap_785)
        for f in range(121785, 121898):
            emu.step(pads[f])
        base_898_i = idx[int(st.rng)]
        # Also print star object positions at f=121898!
        stars_objs = [
            (o["slot"], o["bhv"], [round(v, 1) for v in o["pos"]])
            for o in emu.objects()
            if "star" in o.get("name", "").lower() or o["bhv"] in ("0x007f57f0", "0x007f5790", "0x007f5750", "0x007f5830")
        ]
        print(f"\n[{dname} -{gain}f] base@121898: pos=({st.pos[0]:.1f},{st.pos[1]:.1f},{st.pos[2]:.1f}) act=0x{st.action:08x} rng_i={base_898_i}")
        # Print nearby objects within 400u of Mario at f=121898
        mx, my, mz = st.pos
        near = []
        for o in emu.objects():
            px, py, pz = o["pos"]
            dist = ((px - mx) ** 2 + (py - my) ** 2 + (pz - mz) ** 2) ** 0.5
            if dist < 500:
                near.append((round(dist, 1), o["slot"], o["bhv"], [round(v, 1) for v in o["pos"]]))
        near.sort()
        print(f"  near objects@121898: {near[:8]}")

        # Test B-kick on pf=121785..121792 and check rng at 121898 AND 121900
        for pf in range(121785, 121793):
            emu.restore(snap_785)
            for f in range(121785, pf):
                emu.step(pads[f])
            emu.step((0x4000, pads[pf][1], pads[pf][2]))
            for f in range(pf + 1, 121898):
                emu.step(pads[f])
            d898 = (idx[int(st.rng)] - base_898_i + 32557) % 65114 - 32557
            print(
                f"  B@{pf} -> f=121898 c={st.coins} act=0x{st.action:08x} fv={st.fvel:5.1f} "
                f"pos=({st.pos[0]:6.1f},{st.pos[1]:7.1f},{st.pos[2]:6.1f}) d898={d898:+d}"
            )


def cmd_probe_bkick_walkdust(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    ref_v94_idx = 22282  # 0x953f

    for dname in ("v61b_m4", "g74a_m3"):
        body, gain = build_v093_donor_body(base_raw[1024:], dname)
        pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
        v94_load = V094_LOAD - gain

        emu = cli.Emu("jp")
        st = emu.st
        emu.run_to(pads, 121785)
        snap_785 = emu.snapshot()

        # First print B@121785 from f=121893..121902
        emu.step((0x4000, pads[121785][1], pads[121785][2]))
        for f in range(121786, 121893):
            emu.step(pads[f])
        snap_893 = emu.snapshot()
        prev_i = idx[int(st.rng)]
        print(f"\n=== [{dname} -{gain}f] B@121785 frames 121894..121902 ===")
        for f in range(121893, 121902):
            emu.step(pads[f])
            ci = idx[int(st.rng)]
            dr = (ci - prev_i) % 65114
            prev_i = ci
            print(
                f"  pad[{f}]->f={f+1} *={st.stars} act=0x{st.action:08x} fv={st.fvel:5.1f} "
                f"pos=({st.pos[0]:6.1f},{st.pos[1]:7.1f},{st.pos[2]:6.1f}) dr={dr:2d} rng=0x{st.rng:04x}"
            )

        # Now search compact sequences starting from B@121785 at f=121894 (pad[121894..121902])
        # to trigger dust (+4/+8/+12/...) AND grab S113 + S114 -> check L14A2 & di%4==0!
        # Also test without B@121785? No, on B@121785 Mario is in ACT_IDLE/landing early!
        # Let's check B@121785..121789 + ground dust + jump into S113!
        print(f"=== [{dname} -{gain}f] Searching dust+jump sequences on B@121785..121788 ===")
        # Pad vocabulary for ground dust & jump toward (718, -4500, 1806) / (680, -4500, 1836)
        # Note: walking with full stick from fv=0 triggers PARTICLE_DUST (+4 RNG) on frame 1!
        # Pressing B (punch) or Z (crouch) or stick neutral also varies dust!
        g_opts = [
            ("n", (0x0000, 0, 0)),
            ("wW", (0x0000, -128, 0)),
            ("wE", (0x0000, 127, 0)),
            ("wN", (0x0000, 0, 127)),
            ("wS", (0x0000, 0, -128)),
            ("wNW", (0x0000, -90, 90)),
            ("wSW", (0x0000, -90, -90)),
            ("Z", (0x2000, 0, 0)),
            ("B", (0x4000, 0, 0)),
            ("A", (0x8000, 0, 0)),
            ("Aw", (0x8000, -116, -48)),
            ("An", (0x8000, 30, 90)),
            ("Anw", (0x8000, -90, 90)),
        ]
        # Build 4-frame control window at pad[121895..121898], then pad[121899..121901] jump/GP/neutral
        # Wait: let's first test 1-frame & 2-frame & 3-frame dust at pad[121894..121897] + fixed jump at 121897..121901!
        tail_from_902 = pads[121902 : v94_load + 4]
        for b_pf in (121785, 121786):
            emu.restore(snap_785)
            for f in range(121785, b_pf):
                emu.step(pads[f])
            emu.step((0x4000, pads[b_pf][1], pads[b_pf][2]))
            for f in range(b_pf + 1, 121894):
                emu.step(pads[f])
            snap_start = emu.snapshot()

            # Pre-check: what is rng at 121900 for each 3-frame sequence (p94, p95, p96) followed by jump (p97, p98, p99, p100)?
            jump_seqs = [
                ("j0", [(0x8000, -116, -48), (0x0000, -115, -52), (0x2000, -121, -36), (0x0000, -121, -36), (0x8000, 0, 0)]),
                ("j1", [(0x8000, 0, 0), (0x8000, 0, 0), (0x2000, 0, 0), (0x0000, 0, 0), (0x8000, 0, 0)]),
                ("j2", [(0x8000, 30, 90), (0x0000, 0, 0), (0x2000, 0, 0), (0x0000, 0, 0), (0x0000, 0, 0)]),
                ("j3", [(0x8000, -64, 64), (0x8000, -64, 64), (0x0000, 0, 0), (0x2000, 0, 0), (0x0000, 0, 0)]),
                ("j4", [(0x0000, 0, 0), (0x8000, 0, 0), (0x8000, 0, 0), (0x2000, 0, 0), (0x0000, 0, 0)]),
                ("j5", [(0x0000, 0, 0), (0x8000, -116, -48), (0x0000, -115, -52), (0x2000, -121, -36), (0x0000, 0, 0)]),
                ("j6", [(0x8000, 64, -64), (0x8000, 64, -64), (0x2000, 0, 0), (0x0000, 0, 0), (0x0000, 0, 0)]),
            ]
            # Test combinations of (p94, p95, p96) from subset of g_opts
            sub_g = g_opts[:9]
            got113 = 0
            got114 = 0
            l14_hits = []
            uniq_di = set()
            for n94, p94 in sub_g[:5]:
                for n95, p95 in sub_g:
                    for n96, p96 in sub_g:
                        for jn, jseq in jump_seqs[:4]:
                            emu.restore(snap_start)
                            emu.step(p94)
                            emu.step(p95)
                            emu.step(p96)
                            for jp in jseq:
                                emu.step(jp)
                            if int(st.stars) < 113:
                                continue
                            got113 += 1
                            ok_cf = bool(st.camera_selection_flags & 4)
                            l14_f = None
                            for k, tp in enumerate(tail_from_902):
                                emu.step(tp)
                                if not (st.camera_selection_flags & 4):
                                    ok_cf = False
                                    break
                                if int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2:
                                    l14_f = 121902 + k + 1
                                    break
                            if not ok_cf:
                                continue
                            if int(st.stars) == 114:
                                got114 += 1
                            if l14_f is not None and l14_f < V094_LOAD:
                                r = int(st.rng)
                                di = (idx[r] - ref_v94_idx + 32557) % 65114 - 32557
                                uniq_di.add((V094_LOAD - l14_f, di))
                                if di % 4 == 0 and abs(di) <= 40:
                                    l14_hits.append((-(V094_LOAD - l14_f), abs(di), di, hex(r), f"B@{b_pf}:{n94},{n95},{n96},{jn}"))
            l14_hits.sort()
            print(
                f"  B@{b_pf}: got113={got113} got114={got114} uniq_l14={len(uniq_di)} "
                f"sample={sorted(uniq_di, key=lambda x: (-x[0], abs(x[1])))[:12]}"
            )
            if l14_hits:
                print(f"  [MOD4 HITS!!] {l14_hits[:10]}")


def cmd_probe_idle_dust_s113(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    ref_v94_idx = 22282  # 0x953f

    # Helper to test a short sequence from start_pad (e.g. 121898 or 121895) to grab S113 (100c) then S114 (S6)
    # and run through L6A2 into V094_load!
    # Remember: after S113 grab (stars==113, act==0x1904/0x1307), S113 dance takes ~127f, then ACT_IDLE -> S114 grab!
    # Because S113 grab might happen 0..3f later than base, we dynamically mash A/B during 0x1307 until ACT_IDLE,
    # then jump into S114, then replay the exact base post-S114 pads!
    for dname in ("v61b_m4", "g74a_m3"):
        body, gain = build_v093_donor_body(base_raw[1024:], dname)
        pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
        grab114_f = 122033 - gain  # 122029 for v61b_m4, 122030 for g74a_m3
        post_s114_pads = pads[grab114_f : V094_LOAD - gain]  # exact 380 frames from S114 grab to V094_load!

        # Build starting snapshots:
        # (a) B@121785 at pad=121898 (ACT_IDLE, fv=0!)
        # (b) plain donor at pad=121895 (ACT_FREEFALL_LAND on g74a_m3)
        emu = cli.Emu("jp")
        st = emu.st
        emu.run_to(pads, 121785)
        snap_785 = emu.snapshot()

        starts = []
        # (a) B@121785 -> pad=121898
        emu.restore(snap_785)
        emu.step((0x4000, pads[121785][1], pads[121785][2]))
        for f in range(121786, 121898):
            emu.step(pads[f])
        starts.append((f"{dname}+B@121785@121898", 121898, emu.snapshot(), idx[int(st.rng)]))

        # (b) plain donor -> pad=121895 (on g74a_m3) or 121897 (on v61b_m4)
        p0 = 121895 if dname == "g74a_m3" else 121897
        emu.restore(snap_785)
        for f in range(121785, p0):
            emu.step(pads[f])
        starts.append((f"{dname}_plain@{p0}", p0, emu.snapshot(), idx[int(st.rng)]))

        # Test ground dust + jump/GP sequences to grab S113 while triggering +4/+8/+12 dust!
        dust_pads = [
            ("n", (0x0000, 0, 0)),
            ("wE", (0x0000, 127, 0)),
            ("wW", (0x0000, -128, 0)),
            ("wN", (0x0000, 0, 127)),
            ("wS", (0x0000, 0, -128)),
            ("wNW", (0x0000, -90, 90)),
            ("wSW", (0x0000, -90, -90)),
            ("Z", (0x2000, 0, 0)),
            ("Zw", (0x2000, -128, 0)),
            ("B", (0x4000, 0, 0)),
            ("Bw", (0x4000, -128, 0)),
        ]
        jump_pads = [
            ("A", (0x8000, 0, 0)),
            ("Aw", (0x8000, -128, 0)),
            ("An", (0x8000, 0, 127)),
            ("Anw", (0x8000, -90, 90)),
            ("Asw", (0x8000, -116, -48)),
            ("ZA", (0xa000, 0, 0)),
            ("ZAw", (0xa000, -128, 0)),
        ]

        for sname, sp_f, snap, base_ri in starts:
            print(f"\n=== {sname} (base_ri={base_ri}) ===")
            # First check which single/double dust_pads actually produce dr > base_dr (extra dust RNG calls!)
            emu.restore(snap)
            emu.step((0x0000, 0, 0))
            base_dr1 = (idx[int(st.rng)] - base_ri) % 65114
            dust_yield = []
            for dn, dp in dust_pads:
                emu.restore(snap)
                emu.step(dp)
                dr1 = (idx[int(st.rng)] - base_ri) % 65114
                if dr1 != base_dr1:
                    dust_yield.append((dn, dr1 - base_dr1, hex(int(st.action)), round(st.fvel, 1)))
            print(f"  1f dust yields vs neutral(dr={base_dr1}): {dust_yield}")

            # Now test (0..2 dust frames) + (1..4 jump/air/GP frames) -> grab S113 -> mash to S114 -> post_s114_pads -> V094_load!
            seqs = []
            # 0 dust frames + jump
            for jn, jp in jump_pads:
                seqs.append((f"{jn}", [jp, (0x8000, jp[1], jp[2]), (0x2000, 0, 0), (0x0000, 0, 0)]))
                seqs.append((f"{jn}_noGP", [jp, (0x8000, jp[1], jp[2]), (0x8000, jp[1], jp[2]), (0x0000, 0, 0)]))
            # 1 dust frame + jump
            for dn, dp in dust_pads:
                for jn, jp in jump_pads:
                    seqs.append((f"{dn}+{jn}", [dp, jp, (0x8000, jp[1], jp[2]), (0x2000, 0, 0), (0x0000, 0, 0)]))
                    seqs.append((f"{dn}+{jn}_noGP", [dp, jp, (0x8000, jp[1], jp[2]), (0x8000, jp[1], jp[2]), (0x0000, 0, 0)]))
            # 2 dust frames + jump (subset)
            for dn1, dp1 in dust_pads[:7]:
                for dn2, dp2 in dust_pads[:7]:
                    for jn, jp in jump_pads[:4]:
                        seqs.append((f"{dn1}+{dn2}+{jn}", [dp1, dp2, jp, (0x8000, jp[1], jp[2]), (0x2000, 0, 0)]))

            hits_113 = 0
            hits_114_fast = 0
            mod4_hits = []
            all_fast_di = set()
            for label, seq in seqs:
                emu.restore(snap)
                ok_cf = True
                got_113_at = None
                for p in seq:
                    emu.step(p)
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                    if int(st.stars) == 113 and got_113_at is None:
                        # Check it's 100c (not exiting with S6!)
                        if int(st.action) == 0x00001302:
                            break
                        got_113_at = emu.frame
                        break
                if not ok_cf or got_113_at is None:
                    continue
                # Step a few more frames if still falling into 100c star
                hits_113 += 1
                # Mash through 100c dance (alternate A/B) up to 145 frames until stars==114 or ACT_IDLE
                got_114_at = None
                for k in range(145):
                    if int(st.action) == 0x0C400201:
                        # Jump into S114!
                        emu.step((0x8000, 104, -18))
                    else:
                        emu.step((0x8000 if (k % 2 == 0) else 0x4000, 0, 0))
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                    if int(st.stars) == 114:
                        got_114_at = emu.frame
                        break
                if not ok_cf or got_114_at is None or got_114_at >= 122033:
                    continue  # must be strictly faster than jp_v136's 122033!
                hits_114_fast += 1
                net_gain = 122033 - got_114_at
                # Replay post_s114_pads to V094_load
                for p in post_s114_pads:
                    emu.step(p)
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                if ok_cf and int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2:
                    r = int(st.rng)
                    di = (idx[r] - ref_v94_idx + 32557) % 65114 - 32557
                    all_fast_di.add((net_gain, di))
                    if di % 4 == 0 and abs(di) <= 40:
                        mod4_hits.append((-net_gain, abs(di), di, hex(r), label, got_113_at, got_114_at))
                    if di == 0:
                        print(f"  [JACKPOT di=0!!] -{net_gain}f ({JP_GRAND_STAR-net_gain}) {label} s113@{got_113_at} s114@{got_114_at}")
            mod4_hits.sort()
            print(
                f"  tested={len(seqs)} got113={hits_113} fast114={hits_114_fast} "
                f"uniq_fast_l14={len(all_fast_di)} sample={sorted(all_fast_di, key=lambda x: (-x[0], abs(x[1])))[:15]}"
            )
            if mod4_hits:
                print(f"  [MOD4 HITS ({len(mod4_hits)})!!] {mod4_hits[:12]}")


def cmd_close_v093_dust(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    ref_v94_idx = 22282  # 0x953f

    # First, check exact Star 113 & Star 114 grab mechanics on g74a_m3+B@121785 and v61b_m4+B@121785
    # AND g74a_m3_plain (using neutral to cancel FREEFALL_LAND -> IDLE -> walkdust!)
    for dname in ("v61b_m4", "g74a_m3"):
        body, gain = build_v093_donor_body(base_raw[1024:], dname)
        pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
        grab114_f = 122033 - gain
        post_s114_pads = pads[grab114_f : V094_LOAD - gain]

        emu = cli.Emu("jp")
        st = emu.st
        emu.run_to(pads, 121785)
        snap_785 = emu.snapshot()

        # Check B@121785..121789 AND plain at 121894
        configs = []
        for b_pf in (121785, 121786):
            emu.restore(snap_785)
            for f in range(121785, b_pf):
                emu.step(pads[f])
            emu.step((0x4000, pads[b_pf][1], pads[b_pf][2]))
            for f in range(b_pf + 1, 121898):
                emu.step(pads[f])
            configs.append((f"{dname}+B@{b_pf}", 121898, emu.snapshot()))

        if dname == "g74a_m3":
            emu.restore(snap_785)
            for f in range(121785, 121895):
                emu.step(pads[f])
            configs.append((f"{dname}_plain@121895", 121895, emu.snapshot()))

        # Also check B@121785 with 1f neutral at 121898..121902? No, check walkdust at 121898,
        # THEN jump + GP at every possible frame 121899..121904, AND test all stick angles at ACT_IDLE for S114!
        # Let's include 16 stick directions for walkdust at 121898!
        walk_dirs = [
            ("w0", (0x0000, 127, 0)),
            ("w1", (0x0000, 110, 64)),
            ("w2", (0x0000, 64, 110)),
            ("w3", (0x0000, 0, 127)),
            ("w4", (0x0000, -64, 110)),
            ("w5", (0x0000, -110, 64)),
            ("w6", (0x0000, -128, 0)),
            ("w7", (0x0000, -110, -64)),
            ("w8", (0x0000, -64, -110)),
            ("w9", (0x0000, 0, -128)),
            ("w10", (0x0000, 64, -110)),
            ("w11", (0x0000, 110, -64)),
            ("n", (0x0000, 0, 0)),
            ("Z", (0x2000, 0, 0)),
            ("B", (0x4000, 0, 0)),
        ]
        # After 1f walkdust (at 121898), try jumping immediately (at 121899) with GP at 121900 or 121901 or no GP!
        # Also try 2f walkdust (121898, 121899) + jump (121900) + GP (121901)!
        # Note: Star 113 is falling straight onto Mario around (720..740, -4523, 1785..1808) at f=121901..121904!
        # Wait: if Mario DOESN'T even jump (stays on ground walking/standing!), does Star 113 fall right onto Mario at f=121902..121904?!
        for cname, sp_f, snap in configs:
            print(f"\n=== {cname} (sp_f={sp_f}) ===")
            emu.restore(snap)
            ri_base = idx[int(st.rng)]
            # First check: if we do 1f walkdust (w0..w11) then stand/jump/GP, when does S113 get grabbed and when does 0x1307 start?
            seqs = []
            if sp_f == 121898:
                # 1f dust + stay/walk/jump/GP for up to 7 frames
                for wn, wp in walk_dirs:
                    # Option 1: stay on ground (maybe Star 113 falls straight onto Mario with 0 air frames!)
                    seqs.append((f"{wn}+stay", [wp] + [(0x0000, 0, 0)] * 6))
                    # Option 2: 1f dust + 1f jump + GP
                    for jx, jy in ((0, 0), (-128, 0), (127, 0), (0, 127), (0, -128), (-90, 90), (90, -90), (-116, -48), (30, 90)):
                        seqs.append((f"{wn}+J({jx},{jy})+GP1", [wp, (0x8000, jx, jy), (0x2000, 0, 0), (0x0000, 0, 0), (0x0000, 0, 0)]))
                        seqs.append((f"{wn}+J({jx},{jy})+GP2", [wp, (0x8000, jx, jy), (0x0000, jx, jy), (0x2000, 0, 0), (0x0000, 0, 0)]))
                        seqs.append((f"{wn}+J({jx},{jy})+noGP", [wp, (0x8000, jx, jy), (0x0000, jx, jy), (0x0000, 0, 0), (0x0000, 0, 0)]))
                    # Option 3: 2f dust (wp, wp2) + jump + GP
                    for wn2, wp2 in walk_dirs[:6]:
                        seqs.append((f"{wn}+{wn2}+stay", [wp, wp2] + [(0x0000, 0, 0)] * 5))
                        seqs.append((f"{wn}+{wn2}+J0+GP1", [wp, wp2, (0x8000, 0, 0), (0x2000, 0, 0), (0x0000, 0, 0)]))
                        seqs.append((f"{wn}+{wn2}+Jw+GP1", [wp, wp2, (0x8000, -128, 0), (0x2000, 0, 0), (0x0000, 0, 0)]))
                        seqs.append((f"{wn}+{wn2}+Je+GP1", [wp, wp2, (0x8000, 127, 0), (0x2000, 0, 0), (0x0000, 0, 0)]))
            else:
                # g74a_m3_plain@121895: try neutral(121895) to stop -> ACT_IDLE -> walkdust -> jump!
                for wn, wp in walk_dirs[:12]:
                    for p95 in ((0x0000, 0, 0), (0x2000, 0, 0), (0x4000, 0, 0)):
                        for p96 in ((0x0000, 0, 0), wp, (0x2000, 0, 0)):
                            seqs.append((f"95:{p95[0]}+96:{wn}+J", [p95, p96, wp, (0x8000, 0, 0), (0x2000, 0, 0), (0x0000, 0, 0), (0x0000, 0, 0)]))
                            seqs.append((f"95:{p95[0]}+96:{wn}+stay", [p95, p96, wp, (0x0000, 0, 0), (0x0000, 0, 0), (0x0000, 0, 0), (0x0000, 0, 0)]))

            got113 = 0
            best_s114_f = 999999
            fast_hits = []
            mod4_hits = []
            sample_113 = []
            for label, seq in seqs:
                emu.restore(snap)
                ok_cf = True
                got_113_at = None
                for p in seq:
                    emu.step(p)
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                    if int(st.stars) == 113 and got_113_at is None:
                        if int(st.action) == 0x00001302:
                            break
                        got_113_at = emu.frame
                        break
                if not ok_cf or got_113_at is None:
                    continue
                got113 += 1
                # Mash through 100c dance until ACT_IDLE, then try grabbing S114 (walk/jump toward S114!)
                dance_start = None
                idle_at = None
                for k in range(145):
                    if int(st.action) == 0x00001307 and dance_start is None:
                        dance_start = emu.frame
                    if int(st.action) == 0x0C400201:
                        idle_at = emu.frame
                        break
                    emu.step((0x8000 if (k % 2 == 0) else 0x4000, 0, 0))
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                    if int(st.stars) == 114:
                        break
                if not ok_cf:
                    continue
                if len(sample_113) < 6:
                    sample_113.append((label, got_113_at, dance_start, idle_at, [round(v, 1) for v in st.pos], hex(int(st.rng))))
                # If idle_at is reached, try grabbing S114 in 1..2 frames!
                got_114_at = emu.frame if int(st.stars) == 114 else None
                if got_114_at is None and idle_at is not None and idle_at < 122032:
                    snap_i = emu.snapshot()
                    for sp1 in ((0x8000, 104, -18), (0x8000, 0, 0), (0x8000, -128, 0), (0x8000, 127, 0), (0x8000, 0, 127), (0x8000, 0, -128), (0x0000, 0, 0)):
                        emu.restore(snap_i)
                        emu.step(sp1)
                        if int(st.stars) == 114:
                            got_114_at = emu.frame
                            break
                if got_114_at is None:
                    continue
                if got_114_at < best_s114_f:
                    best_s114_f = got_114_at
                if got_114_at >= 122033:
                    continue
                net_gain = 122033 - got_114_at
                for p in post_s114_pads:
                    emu.step(p)
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                if ok_cf and int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2:
                    r = int(st.rng)
                    di = (idx[r] - ref_v94_idx + 32557) % 65114 - 32557
                    fast_hits.append((net_gain, di, hex(r), label, got_113_at, got_114_at))
                    if di % 4 == 0 and abs(di) <= 40:
                        mod4_hits.append((-net_gain, abs(di), di, hex(r), label, got_113_at, got_114_at))
                    if di == 0:
                        print(f"  [JACKPOT di=0!!] -{net_gain}f ({JP_GRAND_STAR-net_gain}) {label} s113@{got_113_at} s114@{got_114_at}")
            mod4_hits.sort()
            uniq_fd = sorted({(h[0], h[1]) for h in fast_hits}, key=lambda x: (-x[0], abs(x[1])))
            print(f"  tested={len(seqs)} got113={got113} best_s114_f={best_s114_f} fast_l14={len(fast_hits)} uniq={uniq_fd[:15]}")
            print(f"  sample_113={sample_113}")
            if mod4_hits:
                print(f"  [MOD4 HITS ({len(mod4_hits)})!!] {mod4_hits[:12]}")


def cmd_mine_v093_odist(args: argparse.Namespace) -> None:
    import venturi_cli as cli
    from midlevel_0f import build_rng_index

    idx = build_rng_index()
    base_raw = JP_BASE.read_bytes()
    mp = [struct.unpack_from(">Hbb", base_raw[1024:], i * 4) for i in range((len(base_raw) - 1024) // 4)]
    ref_l6_f = 122146
    hub_pads = mp[ref_l6_f : V094_LOAD]
    ref_v94_idx = 22282  # 0x953f

    stick1_deltas = [
        (1, 0), (-1, 0), (0, 1), (0, -1),
        (2, 0), (-2, 0), (0, 2), (0, -2),
        (4, 0), (-4, 0), (0, 4), (0, -4),
        (8, 0), (-8, 0), (0, 8), (0, -8),
        (16, 0), (-16, 0), (0, 16), (0, -16),
    ]
    wiggle2_deltas = [
        (2, 0), (-2, 0), (0, 2), (0, -2),
        (4, 0), (-4, 0), (0, 4), (0, -4),
        (8, 0), (-8, 0), (0, 8), (0, -8),
        (16, 0), (-16, 0), (0, 16), (0, -16),
    ]

    def clamp(v: int) -> int:
        return max(-128, min(127, v))

    donors = [args.donor] if args.donor != "all" else ["v61b_m4", "g74a_m3", "m2f", "v37_m1"]
    frames_to_scan = list(range(121765, 121794)) + list(range(121893, 121904))

    for dname in donors:
        body, gain = build_v093_donor_body(base_raw[1024:], dname)
        pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
        emu = cli.Emu("jp")
        st = emu.st
        emu.run_to(pads, 121765)
        snap_765 = emu.snapshot()

        # Baseline di
        l6_b = None
        for f in range(121765, 122150):
            emu.step(pads[f])
            if int(st.level) == 6 and int(st.area) == 2 and int(st.stars) == 114:
                l6_b = emu.frame
                break
        for hp in hub_pads:
            emu.step(hp)
        base_di = (idx[int(st.rng)] - ref_v94_idx + 32557) % 65114 - 32557
        print(f"\n=== [{dname} -{gain}f] base l6={l6_b} di={base_di:+d} (mod4={base_di%4}) ===")

        uniq = {}
        mod4_hits = []
        emu.restore(snap_765)
        for pf in frames_to_scan:
            while emu.frame < pf:
                emu.step(pads[emu.frame])
            snap_pf = emu.snapshot()
            b0, sx0, sy0 = pads[pf]
            b1, sx1, sy1 = pads[pf + 1]

            ops = []
            for dx, dy in stick1_deltas:
                ops.append((f"s1({dx:+d},{dy:+d})", [(b0, clamp(sx0 + dx), clamp(sy0 + dy))]))
            for dx, dy in wiggle2_deltas:
                ops.append((
                    f"w2({dx:+d},{dy:+d})",
                    [(b0, clamp(sx0 + dx), clamp(sy0 + dy)), (b1, clamp(sx1 - dx), clamp(sy1 - dy))],
                ))
            for label, rep in ops:
                emu.restore(snap_pf)
                ok_cf = True
                for p in rep:
                    emu.step(p)
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                if not ok_cf:
                    continue
                l6_f = None
                for f in range(pf + len(rep), 122150):
                    emu.step(pads[f])
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                    if int(st.level) == 6 and int(st.area) == 2 and int(st.stars) == 114:
                        l6_f = emu.frame
                        break
                if not ok_cf or l6_f is None or l6_f >= ref_l6_f:
                    continue
                ng = ref_l6_f - l6_f
                for hp in hub_pads:
                    emu.step(hp)
                    if not (st.camera_selection_flags & 4):
                        ok_cf = False
                        break
                if ok_cf and int(st.stars) == 114 and int(st.level) == 14 and int(st.area) == 2:
                    r94 = int(st.rng)
                    di = (idx[r94] - ref_v94_idx + 32557) % 65114 - 32557
                    if di != base_di or ng != gain:
                        k2 = (ng, di)
                        if k2 not in uniq:
                            uniq[k2] = (ng, di, di % 4, hex(r94), pf, label, l6_f)
                        if di % 4 == 0 and -48 <= di <= 80:
                            mod4_hits.append((-ng, abs(di), di, hex(r94), pf, label, l6_f))
                        if di == 0:
                            print(f"  [JACKPOT di=0!!] -{ng}f ({JP_GRAND_STAR-ng}) pf={pf} {label} l6={l6_f}")
            emu.restore(snap_pf)

        print(f"  Non-base (gain, di) hits: {len(uniq)}")
        for v in sorted(uniq.values(), key=lambda x: (-x[0], abs(x[1])))[:20]:
            mark = " <--- MOD4 == 0!!" if v[2] == 0 else ""
            print(f"    gain=-{v[0]}f ({JP_GRAND_STAR-v[0]}) di={v[1]:+4d} (m4={v[2]}) rng={v[3]} pf={v[4]} {v[5]} l6={v[6]}{mark}")
        mod4_hits.sort()
        if mod4_hits:
            print(f"  [MOD4 HITS ({len(mod4_hits)})!!] {mod4_hits[:10]}")


def pads_to_body(pads: Sequence[Tuple[int, int, int]]) -> bytes:
    buf = bytearray(len(pads) * 4)
    for i, (b, sx, sy) in enumerate(pads):
        struct.pack_into(">Hbb", buf, i * 4, int(b) & 0xFFFF, int(sx), int(sy))
    return bytes(buf)


def body_to_pads(body: bytes) -> List[Tuple[int, int, int]]:
    n = len(body) // 4
    return [struct.unpack_from(">Hbb", body, i * 4) for i in range(n)]


def build_jp_v093_v61b_v094_5774_pads(
    jp_base: Path = JP_BASE,
    notes_dir: Path = NOTES_DIR,
) -> Dict[str, List[Tuple[int, int, int]]]:
    """Build zero-RAM-edit JP cf=4 V093(v61b_m4 -4f) + 0f-hub(+4 @f122310) -> V094 K=0x5774 (T=122) pads.

    Returns dict with keys:
      - 'idle_122579': ends at +126 ACT_IDLE (fv=597.97, cf=4, -7f ahead of jp_v136 f=122,586!)
      - 'corner_122553': ends at +100 corner pin ((42,0)@+63, (13,5)@+99, corner +95)
    """
    import venturi_cli as cli

    raw = jp_base.read_bytes()
    db, _ = build_v093_donor_body(raw[1024:], "v61b_m4", notes_dir=notes_dir)
    pads = body_to_pads(db)
    # Single 0f-cost L6A2 walkdust edit (+4 RNG calls): 0x6926 -> exact K=0x5774 at V094_load (f=122,408)
    pads[122310] = (0, -68, -11)

    us_idle_path = notes_dir / "us_v135_cf4_ttc_s4_5774_m1fnet_t122_idle_122207.m64"
    us_corner_path = notes_dir / "us_v135_cf4_ttc_s4_5774_m1fnet_t122_corner_122181.m64"
    _, us_idle_pads = cli.read_m64(str(us_idle_path))
    _, us_corner_pads = cli.read_m64(str(us_corner_path))

    # US 5774 load is at pad index 122036 (completed 122037); JP v61b_m4+4 load is at 122408 (completed 122409)
    idle_pads = pads[:122409] + list(us_idle_pads[122037:])
    corner_pads = pads[:122409] + list(us_corner_pads[122037:])
    assert len(idle_pads) == 122579, f"Expected 122579, got {len(idle_pads)}"
    assert len(corner_pads) == 122553, f"Expected 122553, got {len(corner_pads)}"
    return {"idle_122579": idle_pads, "corner_122553": corner_pads}


def build_jp_v097_s5_seeds(
    jp_base: Path = JP_BASE,
    us_base: Path = US_BASE,
    notes_dir: Path = NOTES_DIR,
) -> Dict[str, List[Tuple[int, int, int]]]:
    """Build zero-RAM-edit JP cf=4 V097 TTC:S5 seeds (zero downstream stitching after V097!).

    Returns:
      - 's5_2c35_seed_124402': +2f hub (30f L6A2=52 -> K=0x2c35, ds=+1, corner +93 -> -1f net WR 129,175)
      - 's5_2c35_guide_124463': IL-S5 approach guide through corner (+100) for atlas_search --guide-m64
      - 's5_c792_seed_124400': 0f hub (V096 f123913..14 flip + L6A2 -> K=0xc792, corner +93 -> -3f net WR 129,173)
      - 's5_c792_guide_124461': IL-S5 approach guide through corner (+100) for atlas_search --guide-m64
    """
    import venturi_cli as cli
    from us_ttc_t122_hub_bank import VISIT_META, load_il_approaches
    from us_ttc_s5_s1_wr import build_s5_2c35_m1fnet_l6a2_30

    _, jp_pads = cli.read_m64(str(jp_base))
    _, us_pads = cli.read_m64(str(us_base))
    ils = load_il_approaches(length=17 + 100)
    s5_il = ils["S5"]
    shift = 378  # Exact measured constant frame offset between JP v136 and US v135 on V094..V097

    # 1. V097 S5 K=0x2c35 (+2f hub, 30f L6A2=52, ds=+1, corner +93)
    m5 = VISIT_META["S5"]
    l6_52 = build_s5_2c35_m1fnet_l6a2_30(us_pads)
    s5_2c35_k = list(jp_pads[: m5["hub_start"] + shift]) + l6_52 + list(jp_pads[m5["hub_end"] + shift : m5["K"] + shift])
    # +39 IDLE seed = K + 17 (a1) + 39 = K + 56
    s5_2c35_seed = s5_2c35_k + list(s5_il[: 17 + 39])
    s5_2c35_guide = s5_2c35_k + list(s5_il[: 17 + 100])
    assert len(s5_2c35_seed) == 124402, f"Expected 124402, got {len(s5_2c35_seed)}"
    assert len(s5_2c35_guide) == 124463, f"Expected 124463, got {len(s5_2c35_guide)}"

    # 2. V097 S5 K=0xc792 (0f hub, V096 f123913..123914 flip, corner +93)
    _, us_c792 = cli.read_m64(str(notes_dir / "us_v135_cf4_ttc_s5_c792_0fhub_seed_124022.m64"))
    _, us_c792_g = cli.read_m64(str(notes_dir / "us_v135_cf4_ttc_s5_c792_il_approach_GUIDE_ONLY_not_a_result_124083.m64"))
    first_d = next(i for i in range(len(us_c792)) if us_c792[i] != us_pads[i])
    s5_c792_seed = list(jp_pads[: first_d + shift]) + list(us_c792[first_d:])
    s5_c792_guide = list(jp_pads[: first_d + shift]) + list(us_c792_g[first_d:])
    assert len(s5_c792_seed) == 124400, f"Expected 124400, got {len(s5_c792_seed)}"
    assert len(s5_c792_guide) == 124461, f"Expected 124461, got {len(s5_c792_guide)}"

    return {
        "s5_2c35_seed_124402": s5_2c35_seed,
        "s5_2c35_guide_124463": s5_2c35_guide,
        "s5_c792_seed_124400": s5_c792_seed,
        "s5_c792_guide_124461": s5_c792_guide,
    }


def cmd_export_jp_ttc_seeds(args: argparse.Namespace) -> None:
    import venturi_cli as cli

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    hdr = JP_BASE.read_bytes()[:1024]

    v094 = build_jp_v093_v61b_v094_5774_pads()
    v097 = build_jp_v097_s5_seeds()

    exports = [
        ("jp_v136_cf4_v093_v61b_m4_v094_5774_m7f_t122_idle_122579.m64", v094["idle_122579"], 114),
        ("jp_v136_cf4_v093_v61b_m4_v094_5774_m7f_t122_corner_122553.m64", v094["corner_122553"], 114),
        ("jp_v136_cf4_ttc_s5_2c35_m1fnet_ds1_seed_124402.m64", v097["s5_2c35_seed_124402"], 117),
        ("jp_v136_cf4_ttc_s5_2c35_m1fnet_ds1_il_GUIDE_ONLY_not_a_result_124463.m64", v097["s5_2c35_guide_124463"], 117),
        ("jp_v136_cf4_ttc_s5_c792_0fhub_seed_124400.m64", v097["s5_c792_seed_124400"], 117),
        ("jp_v136_cf4_ttc_s5_c792_il_GUIDE_ONLY_not_a_result_124461.m64", v097["s5_c792_guide_124461"], 117),
    ]

    for fname, pads, exp_stars in exports:
        out_path = out_dir / fname
        blob = pack_m64(hdr, pads_to_body(pads))
        out_path.write_bytes(blob)
        emu = cli.Emu("jp")
        st = emu.st
        for p in pads:
            emu.step(p)
        print(
            f"EXPORTED {fname}: len={len(pads)} stars={int(st.stars)} (exp={exp_stars}) "
            f"lvl={int(st.level)}.{int(st.area)} act={int(st.action):#010x} "
            f"pos=({st.pos[0]:.1f},{st.pos[1]:.1f},{st.pos[2]:.1f}) fv={st.fvel:.2f} "
            f"cf={int(st.camera_selection_flags)} rng={int(st.rng):#06x} sha={sha256_bytes(blob)[:12]}",
            flush=True,
        )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("downstream-check")
    sp.add_argument("--dgts", default="0,-1,-2,-3,-4,-5,-6,-7,-8")
    sp.set_defaults(func=cmd_downstream_check)

    sp = sub.add_parser("inspect-b3")
    sp.set_defaults(func=cmd_inspect_b3)

    sp = sub.add_parser("probe-v093")
    sp.set_defaults(func=cmd_probe_v093)

    sp = sub.add_parser("export-donor")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.add_argument("--out", required=True)
    sp.set_defaults(func=cmd_export_donor)

    sp = sub.add_parser("trace-rng-postwdw")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.set_defaults(func=cmd_trace_rng_postwdw)

    sp = sub.add_parser("inspect-v093-tail")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.set_defaults(func=cmd_inspect_v093_tail)

    sp = sub.add_parser("debug-v093-scramble")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.set_defaults(func=cmd_debug_v093_scramble)

    sp = sub.add_parser("probe-s114-finish")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.set_defaults(func=cmd_probe_s114_finish)

    sp = sub.add_parser("probe-s113-finish")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.set_defaults(func=cmd_probe_s113_finish)

    sp = sub.add_parser("scan-v093-pokes")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.set_defaults(func=cmd_scan_v093_pokes)

    sp = sub.add_parser("probe-100c-land")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.set_defaults(func=cmd_probe_100c_land)

    sp = sub.add_parser("diag-v093-levers")
    sp.add_argument("donor", choices=sorted(V093_DONORS.keys()))
    sp.set_defaults(func=cmd_diag_v093_levers)

    sp = sub.add_parser("solve-v093-wr")
    sp.set_defaults(func=cmd_solve_v093_wr)

    sp = sub.add_parser("probe-bkick-walkdust")
    sp.set_defaults(func=cmd_probe_bkick_walkdust)

    sp = sub.add_parser("probe-idle-dust-s113")
    sp.set_defaults(func=cmd_probe_idle_dust_s113)

    sp = sub.add_parser("close-v093-dust")
    sp.set_defaults(func=cmd_close_v093_dust)

    sp = sub.add_parser("mine-v093-odist")
    sp.add_argument("--donor", default="all")
    sp.set_defaults(func=cmd_mine_v093_odist)

    sp = sub.add_parser("export-jp-ttc-seeds")
    sp.add_argument("--out-dir", default=str(NOTES_DIR))
    sp.set_defaults(func=cmd_export_jp_ttc_seeds)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
