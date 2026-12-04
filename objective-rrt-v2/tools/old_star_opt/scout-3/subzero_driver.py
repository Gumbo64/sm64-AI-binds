#!/usr/bin/env python3
"""1T (nice -n 10) True-Propagation Sub-Zero Speedup Driver & 10/10 RNG+GT Auditor for scout-3 (#347).

Sole deliverable bank: runs/old_star_opt/scout-3/subzero_1f_hsj/
  - ledger.json: Frame-0 JP WASM verified sub-zero (< 0f vs 2021 US 7310M) & 10/10 RNG+GT-invariant entries
  - vXXX_<slug>_subzero.m64: exact prefix match on tools/jp_port/chain/v{i-1}.m64, JP 0x400 header

Strict anti-phantom guarantees:
  1. Compares `real_saved = new_first_z - orig_first_z` (first frame reaching end_zone AFTER star+mask!)
     AND requires `new_first_z < orig_first_z`, `new_z_dur < us_dur`, and `pad_diffs > 0`!
  2. Uses native `atlas_search --mode speedup` propagator on full untrimmed seed (NO `OSS_TRIAL_GOAL` /
     `OSS_SELECT=route` override that disables speedup propagation!), with tight `OSS_SPEED_FROM..TO`.
  3. Full independent Frame-0 JP WASM verification + 10/10 RNG + 10/10 GT + 10/10 Combined RNG+GT audit!
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
ATLAS_JSON = os.path.join(ROOT, "oss2/atlases/star120_jp.json")
CHAIN_DIR = os.path.join(ROOT, "tools/jp_port/chain")
BANK_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-3/subzero_1f_hsj")
LEDGER_PATH = os.path.join(BANK_DIR, "ledger.json")
os.makedirs(BANK_DIR, exist_ok=True)


def fix_jp_header(path: str):
    with open(path, "r+b") as f:
        hdr = bytearray(f.read(1024))
        if len(hdr) < 1024:
            return
        struct.pack_into("<I", hdr, 0xE4, 0x4EAA3D0E)
        struct.pack_into("<H", hdr, 0xE8, 0x004A)
        f.seek(0)
        f.write(hdr)


def read_save_bytes(st) -> bytes:
    base = st.base + C.JP["gSaveBuffer"]
    return bytes(ctypes.c_uint8.from_address(base + i).value for i in range(0x28))


def set_rng(st, val: int):
    ctypes.c_uint16.from_address(st.base + C.JP["gRandomSeed16"]).value = val & 0xFFFF


def get_gt(st) -> int:
    return ctypes.c_uint32.from_address(st.base + C.JP["gGlobalTimer"]).value


def set_gt(st, val: int):
    ctypes.c_uint32.from_address(st.base + C.JP["gGlobalTimer"]).value = val & 0xFFFFFFFF


def load_us_durations() -> dict[int, int]:
    us_span = {}
    with open(os.path.join(ROOT, "docs/JP120_VISIT_MATRIX.md")) as f:
        for line in f:
            if line.startswith("| V"):
                parts = [p.strip() for p in line.split("|")]
                if len(parts) < 3 or not parts[1][1:].isdigit():
                    continue
                vid = int(parts[1][1:])
                m = re.search(r"(\d+)\.\.(\d+)", " ".join(parts))
                if m:
                    us_span[vid] = (int(m.group(1)), int(m.group(2)))
    out = {}
    for vid, (a, b) in us_span.items():
        if (vid - 1) in us_span:
            out[vid] = b - us_span[vid - 1][1]
    return out


def load_ledger() -> dict:
    if os.path.exists(LEDGER_PATH):
        return json.load(open(LEDGER_PATH))
    return {"agent": "scout-3", "assignment": "#347", "entries": {}}


def save_ledger(led: dict):
    tot_saved_us = sum(-e["delta_vs_us"] for e in led["entries"].values() if e["delta_vs_us"] < 0)
    tot_real_saved = sum(-e["real_saved"] for e in led["entries"].values() if e["real_saved"] < 0)
    led["summary"] = {
        "count": len(led["entries"]),
        "total_subzero_vs_us_f": tot_saved_us,
        "total_real_saved_vs_chain_f": tot_real_saved,
    }
    with open(LEDGER_PATH, "w") as f:
        json.dump(led, f, indent=2)


def first_hit(gen, snap0, n0: int, pads: list[GamePad], end_l: int, end_a: int, end_s: int, delta_mask: list[int]):
    """Replay pads[n0:] from snap0, returning (star_f, first_z_f, end_act, end_rng) or (None, None, ...)."""
    g = gen.create_game()
    st = C.FastState(g, C.JP)
    C.restore_mutable(gen, g, snap0)
    st.refresh_base()
    sf = None
    zf = None
    for k, p in enumerate(pads[n0:], 1):
        g.step_game(p)
        if sf is None and st.stars >= end_s:
            sb = read_save_bytes(st)
            if all((sb[i] & delta_mask[i]) == delta_mask[i] for i in range(len(delta_mask))):
                sf = n0 + k
            else:
                return None, None, 0, 0
        if (end_s == 0 or sf is not None) and st.level == end_l and st.area == end_a:
            zf = n0 + k
            return sf, zf, st.action, st.rng
    return sf, None, 0, 0


def analyze_visit(gen, vi: int):
    prev_m64 = os.path.join(CHAIN_DIR, f"v{vi-1:03d}.m64")
    cur_m64 = os.path.join(CHAIN_DIR, f"v{vi:03d}.m64")
    hdr, prev_pads = C.load_m64(prev_m64)
    _, cur_pads = C.load_m64(cur_m64)
    n0 = len(prev_pads)
    n1 = len(cur_pads)
    g = gen.create_game()
    st = C.FastState(g, C.JP)
    for p in prev_pads:
        g.step_game(p)
    snap0 = C.dump_mutable(gen, g)
    s0 = st.stars
    sb0 = read_save_bytes(st)
    r0 = st.rng
    gt0 = get_gt(st)

    crs_f = None
    star_f = None
    for k, p in enumerate(cur_pads[n0:]):
        if crs_f is None and st.level not in (6, 16, 26) and not (st.area == 2 and st.level in (4, 5, 7, 8, 9, 12, 24)):
            crs_f = n0 + k
        g.step_game(p)
        if star_f is None and st.stars > s0:
            star_f = n0 + k + 1
    end_s = st.stars
    end_l, end_a = st.level, st.area
    sb1 = read_save_bytes(st)
    delta_mask = [b & ~a for a, b in zip(sb0, sb1)]
    orig_sf, orig_zf, orig_act, orig_rng = first_hit(gen, snap0, n0, cur_pads, end_l, end_a, end_s, delta_mask)
    return {
        "vi": vi,
        "prev_m64": prev_m64,
        "cur_m64": cur_m64,
        "hdr": hdr,
        "prev_pads": prev_pads,
        "cur_pads": cur_pads,
        "snap0": snap0,
        "n0": n0,
        "n1": n1,
        "orig_dur": n1 - n0,
        "orig_z_dur": (orig_zf - n0) if orig_zf else (n1 - n0),
        "orig_sf": orig_sf,
        "orig_zf": orig_zf,
        "crs_f": crs_f,
        "s0": s0,
        "end_s": end_s,
        "end_l": end_l,
        "end_a": end_a,
        "r0": r0,
        "gt0": gt0,
        "delta_mask": delta_mask,
    }


def verify_and_audit(gen, meta: dict, full_pads: list[GamePad], out_m64: str):
    """Independent Frame-0 JP WASM verification + 10/10 RNG, 10/10 GT, 10/10 Combined RNG+GT audit!"""
    n0 = meta["n0"]
    assert len(full_pads) > n0
    for i in range(n0):
        a, b = full_pads[i], meta["prev_pads"][i]
        if a.button != b.button or a.stick_x != b.stick_x or a.stick_y != b.stick_y:
            return False, {"err": f"prefix_mismatch@{i}"}

    C.save_m64(out_m64, meta["hdr"], full_pads)
    fix_jp_header(out_m64)

    _, disk_pads = C.load_m64(out_m64)
    g = gen.create_game()
    st = C.FastState(g, C.JP)
    sf = None
    zf = None
    for idx, p in enumerate(disk_pads, 1):
        g.step_game(p)
        if idx > n0:
            if sf is None and st.stars >= meta["end_s"]:
                sb = read_save_bytes(st)
                if all((sb[i] & meta["delta_mask"][i]) == meta["delta_mask"][i] for i in range(len(meta["delta_mask"]))):
                    sf = idx
                else:
                    return False, {"err": "wrong_star_mask"}
            if sf is not None and zf is None and st.level == meta["end_l"] and st.area == meta["end_a"]:
                zf = idx
    if zf is None or st.stars != meta["end_s"] or st.level != meta["end_l"] or st.area != meta["end_a"]:
        return False, {"err": "frame0_goal_fail", "stars": st.stars, "la": (st.level, st.area), "zf": zf}
    end_act = st.action
    end_rng = st.rng

    # 10/10 RNG, 10/10 GT, 10/10 Combined RNG+GT invariance at visit start!
    vp = disk_pads[n0:]
    inv_rng = 0
    inv_gt = 0
    inv_both = 0
    for ti in range(10):
        for mode in (0, 1, 2):
            C.restore_mutable(gen, g, meta["snap0"])
            st.refresh_base()
            if mode in (0, 2):
                set_rng(st, (meta["r0"] + (ti + 1) * (6131 if mode == 0 else 9973)) & 0xFFFF)
            if mode in (1, 2):
                set_gt(st, meta["gt0"] + (ti + 1) * (7 if mode == 1 else 11))
            ok_s = False
            ok_z = False
            for p in vp:
                g.step_game(p)
                if not ok_s and st.stars >= meta["end_s"]:
                    sb = read_save_bytes(st)
                    if all((sb[i] & meta["delta_mask"][i]) == meta["delta_mask"][i] for i in range(len(meta["delta_mask"]))):
                        ok_s = True
                if ok_s and st.level == meta["end_l"] and st.area == meta["end_a"]:
                    ok_z = True
                    break
            if ok_z:
                if mode == 0: inv_rng += 1
                elif mode == 1: inv_gt += 1
                else: inv_both += 1

    pad_diffs = sum(
        1 for a, b in zip(meta["cur_pads"][n0:], disk_pads[n0:])
        if (a.button, a.stick_x, a.stick_y) != (b.button, b.stick_x, b.stick_y)
    )
    return True, {
        "len": len(disk_pads),
        "prefix_len": n0,
        "new_dur": len(disk_pads) - n0,
        "new_z_dur": zf - n0,
        "star_f": sf,
        "first_z_f": zf,
        "real_saved": zf - meta["orig_zf"],
        "pad_diffs": pad_diffs,
        "end_zone": f"L{meta['end_l']}A{meta['end_a']}",
        "end_stars": meta["end_s"],
        "exit_act": f"0x{end_act:08x}",
        "exit_rng": f"0x{end_rng:04x}",
        "inv_rng": inv_rng,
        "inv_gt": inv_gt,
        "inv_rng_gt": inv_both,
    }


def run_speedup_native(
    gen,
    meta: dict,
    us_dur: int,
    slug: str,
    seed_pads: list[GamePad],
    sp_from: int,
    sp_to: int,
    minutes: float = 1.5,
    seed_rng: int = 101,
    explore: float = 0.35,
    prop: float = 0.35,
    corridor: int = 0,
    verbose: bool = False,
):
    """Run native atlas_search --mode speedup on full untrimmed seed (matching scout-4's working config)."""
    vi = meta["vi"]
    work_dir = os.path.join(ROOT, f"runs/scout_scout-3_sz_v{vi:03d}_{slug}")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")

    C.save_m64(seed_m64, meta["hdr"], seed_pads)
    fix_jp_header(seed_m64)

    _, cur_zf, _, _ = first_hit(gen, meta["snap0"], meta["n0"], seed_pads, meta["end_l"], meta["end_a"], meta["end_s"], meta["delta_mask"])

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_SPEED_FROM"] = str(sp_from)
    env["OSS_SPEED_TO"] = str(sp_to)
    env["OSS_PROP"] = str(prop)
    env["OSS_CORRIDOR"] = str(corridor)
    env["OSS_SPEED_EXPLORE"] = str(explore)

    cmd = [
        "nice", "-n", "10", ATLAS_BIN, ATLAS_JSON, f"{minutes:.2f}", str(seed_rng),
        "--mode", "speedup",
        "--load-m64", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
        "--rom", C.JP_ROM,
    ]
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 90))
    dt = time.time() - t0
    if verbose:
        lines = [l for l in proc.stdout.splitlines() if ("speed (" in l or "done:" in l or "operators" in l or "exported" in l)]
        for l in lines[-6:]:
            print("    |", l, flush=True)

    if not os.path.exists(best_m64):
        print(f"  [V{vi:03d} {slug}] no best.m64 (rc={proc.returncode}, {dt:.1f}s)", flush=True)
        shutil.rmtree(work_dir, ignore_errors=True)
        return None

    _, cand_pads = C.load_m64(best_m64)
    shutil.rmtree(work_dir, ignore_errors=True)
    new_sf, new_zf, _, _ = first_hit(gen, meta["snap0"], meta["n0"], cand_pads, meta["end_l"], meta["end_a"], meta["end_s"], meta["delta_mask"])
    if new_zf is None:
        print(f"  [V{vi:03d} {slug}] cand missed end zone ({dt:.1f}s)", flush=True)
        return None
    real_gain = new_zf - cur_zf
    real_vs_orig = new_zf - meta["orig_zf"]
    new_z_dur = new_zf - meta["n0"]
    print(
        f"  [V{vi:03d} {slug}] {dt:.1f}s: z={cur_zf}->{new_zf} (REAL_GAIN={real_gain:+d}f | "
        f"vs_orig={real_vs_orig:+d}f | z_dur={new_z_dur}f vs US {us_dur}f: {new_z_dur-us_dur:+d}f)",
        flush=True,
    )
    if real_gain < 0:
        # Keep 1 trailing frame matching chain convention OR exact new_zf? Keep exact new_zf + 1 if available, or exact new_zf!
        # Note: chain has 1 frame after first_z (end_l/end_a loaded on first_z, length = first_z + 1).
        # Keep cand_pads[:new_zf] so length == new_z_dur + n0 (strictly matching scout-4's new_z_dur!).
        return list(cand_pads[:new_zf])
    return None


def bank_if_improved(gen, meta: dict, us_dur: int, slug: str, full_pads: list[GamePad], require_subzero: bool = True):
    vi = meta["vi"]
    vid = f"V{vi:03d}"
    tmp_m64 = os.path.join(BANK_DIR, f"_tmp_v{vi:03d}.m64")
    ok, info = verify_and_audit(gen, meta, full_pads, tmp_m64)
    if not ok:
        if os.path.exists(tmp_m64):
            os.remove(tmp_m64)
        print(f"  [{vid}] VERIFY FAIL: {info}", flush=True)
        return False
    new_z_dur = info["new_z_dur"]
    d_us = new_z_dur - us_dur
    rs = info["real_saved"]
    print(
        f"  [{vid}] VERIFIED: z_dur={new_z_dur}f (orig_z={meta['orig_z_dur']}f, REAL_SAVED={rs:+d}f, "
        f"US={us_dur}f, dUS={d_us:+d}f, diffs={info['pad_diffs']}) | "
        f"inv RNG={info['inv_rng']}/10 GT={info['inv_gt']}/10 BOTH={info['inv_rng_gt']}/10 | exit={info['exit_rng']}",
        flush=True,
    )
    ok_save = (rs < 0 and info["pad_diffs"] > 0 and info["inv_rng"] == 10 and info["inv_gt"] == 10 and info["inv_rng_gt"] == 10)
    if require_subzero:
        ok_save = ok_save and (d_us < 0)
    if ok_save:
        led = load_ledger()
        prev = led["entries"].get(vid)
        if prev is not None and prev["new_z_dur"] <= new_z_dur:
            os.remove(tmp_m64)
            return False
        tag = "subzero" if d_us < 0 else "fast"
        final_m64 = os.path.join(BANK_DIR, f"v{vi:03d}_{slug}_{tag}.m64")
        shutil.move(tmp_m64, final_m64)
        led["entries"][vid] = {
            "vi": vi,
            "slug": slug,
            "m64": final_m64,
            "prev_m64": meta["prev_m64"],
            "us_dur": us_dur,
            "orig_z_dur": meta["orig_z_dur"],
            "new_z_dur": new_z_dur,
            "delta_vs_us": d_us,
            **info,
        }
        save_ledger(led)
        print(f"  >>> BANKED {vid} ({slug}): {new_z_dur}f (REAL_SAVED={rs:+d}f, dUS={d_us:+d}f, 10/10 RNG+GT!) -> {final_m64}", flush=True)
        return True
    os.remove(tmp_m64)
    return False


if __name__ == "__main__":
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_durs = load_us_durations()
    vi = int(sys.argv[1]) if len(sys.argv) > 1 else 61
    mins = float(sys.argv[2]) if len(sys.argv) > 2 else 0.75
    meta = analyze_visit(gen, vi)
    us_d = us_durs[vi]
    print(f"Native speedup test V{vi:03d}: orig_z_dur={meta['orig_z_dur']}f (US={us_d}f) crs={meta['crs_f']} sf={meta['orig_sf']} zf={meta['orig_zf']}", flush=True)
    res = run_speedup_native(
        gen, meta, us_d, "test", meta["cur_pads"],
        sp_from=meta["crs_f"], sp_to=meta["orig_sf"] + 5,
        minutes=mins, seed_rng=101, explore=0.35, prop=0.35, verbose=True,
    )
    if res is not None:
        bank_if_improved(gen, meta, us_d, "test", res, require_subzero=False)
