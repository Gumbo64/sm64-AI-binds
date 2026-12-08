#!/usr/bin/env python3
"""Mine empirically verified 0f (and <=2f) RNG toggle banks on US 7310M and live JP seeds.

Core insight (SM64 warp-reset 0f RNG manip):
  Inside any RNG-independent course visit or hub walk, a 0f micro-perturbation (stick angle/mag
  wiggle, dust/skid/jump/dive/crouch/C-button/menu-mash timing) does NOT need Mario to reconverge
  bit-for-bit mid-course: every Star Grab -> Castle Exit -> Painting Entry resets Mario's position
  to exact 0.00u on the exact same frame (`cost_frames = 0`), while propagating a brand-new
  gRandomSeed16 cleanly into the target visit!

Outputs JSON in exact `tools/gpu_matrix/rng_composer.py` `load_toggle_bank()` schema:
  {
    "rom": "jp" | "us",
    "seed_m64": ...,
    "target_visit": ...,
    "target_frame": ...,
    "base_rng": ...,
    "base_rng_idx": ...,
    "stats": {...},
    "sites": [
      {
        "site_id": "...",
        "visit_idx": ...,
        "segment": "...",
        "frame": f,
        "kind": "stick_wiggle" | "btn_toggle" | "cam_toggle" | "delay_1f" | ...,
        "action": "0x...",
        "options": [
          {
            "label": "...",
            "cost_frames": 0,
            "delta_rng": <1..65113>,
            "start_frame": f,
            "replace_len": 1,
            "new_pads": [[btn, sx, sy]],
            "end_dist": 0.0,
            "nonlinear": false
          }
        ]
      }
    ]
  }
"""
import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from pathlib import Path

BASE = str(Path(__file__).resolve().parents[3])
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools"))

from rng_edits import CAMERA_COOLDOWN, camera_space

jc = SM64GameGenerator = GamePad = None


def _load_core():
    global jc, SM64GameGenerator, GamePad
    import jp_core as jc
    from sm64_binds import SM64GameGenerator, GamePad


SNOW_ZONES = {(5, 1), (10, 1)}
STAR_DANCES = {0x1302, 0x1303, 0x1307}


def viewer_penalty(kind):
    return {"stick_wiggle": 0, "stick_wiggle_2f": 1,
            "btn_toggle": 2, "cam_toggle": 1000, "delay_1f": 3}[kind]


def mario_pose(state):
    return state.pos, state.vel, state.yaw, state.action


def camera_probe_allowed(level, area, action, pads, frame):
    return (level, area) in SNOW_ZONES and action in STAR_DANCES and camera_space(pads, frame)

# Pure-Python exact SM64 random_u16() 65,114-cycle table (bit-identical to gpu_matrix.state_hash)
def _rng_step(s):
    if s == 22026:
        s = 0
    s0 = ((s & 0x00FF) << 8) ^ s
    s = ((s0 & 0x00FF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0x00FF) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        s = 0 if s1 == 43605 else (s1 ^ 0x1FF4)
    else:
        s = s1 ^ 0x8180
    return s & 0xFFFF

RNG_INDEX = {}
_s = 0
for _i in range(70000):
    if _s in RNG_INDEX:
        break
    RNG_INDEX[_s] = _i
    _s = _rng_step(_s)
RNG_CYCLE_LEN = len(RNG_INDEX)

def rng_distance(src, dst):
    if src not in RNG_INDEX or dst not in RNG_INDEX:
        return None
    return (RNG_INDEX[dst] - RNG_INDEX[src]) % RNG_CYCLE_LEN

OUT_DIR = os.path.join(BASE, "tools/tas120_explore/rng_toggles")


def clamp_s8(v):
    return max(-128, min(127, int(v)))


def gen_variants(p0, p1, include_delay=True, camera=False):
    """Generate top 11 high-yield 0f (and optional 1f) micro-perturbations at frame f."""
    b, sx, sy = p0
    b1, sx1, sy1 = p1
    out = []
    # 1. 0f single-frame stick perturbations (dust/skid/run-angle/landing-angle)
    for dx, dy in [(6, 0), (-6, 0), (0, 6), (18, 0), (0, -18)]:
        nsx, nsy = clamp_s8(sx + dx), clamp_s8(sy + dy)
        if (nsx, nsy) != (sx, sy):
            out.append((f"stick_{dx:+d}_{dy:+d}", "stick_wiggle", 0, 1, [(b, nsx, nsy)]))
    # 2. 0f 2-frame zero-net-displacement stick wiggle (+d, -d)
    for dx, dy in [(24, 0), (0, 24)]:
        out.append((f"wiggle2_{dx:+d}_{dy:+d}", "stick_wiggle_2f", 0, 2,
                    [(b, clamp_s8(sx + dx), clamp_s8(sy + dy)),
                     (b1, clamp_s8(sx1 - dx), clamp_s8(sy1 - dy))]))
    for name, bit in (("Z", 0x2000), ("B", 0x4000)):
        out.append((f"btn_{name}", "btn_toggle", 0, 1, [(b ^ bit, sx, sy)]))
    if camera:
        for name, bit in (("CL", 0x0002), ("CR", 0x0001), ("R", 0x0010)):
            out.append((f"btn_{name}", "cam_toggle", 0, 1, [(b | bit, sx, sy)]))
    # 4. Optional 1f neutral delay (fallback if 0f sites are scarce)
    if include_delay:
        out.append(("delay_1f", "delay_1f", 1, 1, [(0, 0, 0), (b, sx, sy)]))
    return out


# Global worker state
_W = {}


def _init_worker(rom_path, rom_tag, pads_tup):
    _load_core()
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    addr = jc.JP if rom_tag == "jp" else jc.US
    st = jc.FastState(g, addr)
    pads = [GamePad(b, sx, sy) for (b, sx, sy) in pads_tup]
    _W["gen"] = gen
    _W["g"] = g
    _W["st"] = st
    _W["pads"] = pads
    _W["tup"] = pads_tup


def _probe_chunk(job):
    """Test candidate sites inside one segment chunk against its segment exit reset."""
    snap_f, snap_chunks, frames_to_test, seg_end_f, ref_seg_end, seg_info, include_delay = job
    gen = _W["gen"]
    g = _W["g"]
    st = _W["st"]
    pads = _W["pads"]
    tup = _W["tup"]

    hits = []
    # Walk forward from snap_f to max(frames_to_test), caching snapshots at each test frame
    jc.restore_mutable(gen, g, snap_chunks)
    st.refresh_base()
    cur_f = snap_f

    for f in frames_to_test:
        while cur_f < f:
            g.step_game(pads[cur_f])
            cur_f += 1
        act = st.action
        # Include controllable frames AND dialog/menu/landing frames (free 0f toggles!)
        site_snap = jc.dump_mutable(gen, g)
        p0 = tup[f]
        p1 = tup[f + 1] if (f + 1) < len(tup) else (0, 0, 0)

        camera = camera_probe_allowed(st.level, st.area, act, tup, f)
        camera_pose = None
        if camera:
            g.step_game(pads[f])
            camera_pose = mario_pose(st)
        found_opts = []
        seen_drng = set()
        for label, kind, cost, rlen, new_p in gen_variants(p0, p1, include_delay, camera):
            if f + rlen > seg_end_f:
                continue
            jc.restore_mutable(gen, g, site_snap)
            st.refresh_base()
            # Apply replacement pads
            for b, sx, sy in new_p:
                g.step_game(GamePad(b, sx, sy))
            if kind == "cam_toggle" and mario_pose(st) != camera_pose:
                continue
            # Replay remaining original pads to seg_end_f
            for k in range(f + rlen, seg_end_f):
                g.step_game(pads[k])
            # Check exact state preservation at seg_end_f!
            if (st.level != ref_seg_end["level"]
                or st.area != ref_seg_end["area"]
                or st.stars != ref_seg_end["stars"]
                or st.save_flags != ref_seg_end["sf"]
                or st.course_stars != ref_seg_end["cs"]):
                continue
            p = st.pos
            rp = ref_seg_end["pos"]
            ed = ((p[0] - rp[0]) ** 2 + (p[1] - rp[1]) ** 2 + (p[2] - rp[2]) ** 2) ** 0.5
            if not ed <= 1.0:
                continue
            dr = rng_distance(ref_seg_end["rng"], st.rng)
            if dr is None or dr == 0 or dr in seen_drng:
                continue
            seen_drng.add(dr)
            found_opts.append({
                "label": label,
                "kind": kind,
                "viewer_penalty": viewer_penalty(kind),
                "base_pads": tup[f:f + rlen],
                "cost_frames": cost,
                "delta_rng_local": int(dr),
                "start_frame": int(f),
                "replace_len": int(rlen),
                "new_pads": [list(x) for x in new_p],
                "local_end_dist": round(ed, 4),
            })

        # Restore back to f for advancing cur_f
        jc.restore_mutable(gen, g, site_snap)
        st.refresh_base()

        if found_opts:
            # Prefer 0f options first; keep up to 4 distinct options per site
            found_opts.sort(key=lambda o: (o["cost_frames"], o["viewer_penalty"], o["local_end_dist"]))
            hits.append({
                "site_id": f"{seg_info['tag']}_f{f}",
                "visit_idx": seg_info["visit_idx"],
                "segment": seg_info["tag"],
                "frame": int(f),
                "action": hex(act),
                "kind": found_opts[0]["kind"],
                "options": found_opts[:4],
            })
    return hits


def _verify_to_target(job):
    """Full end-to-end replay from earliest site snapshot to target_frame (checks exact end_dist & delta_rng)."""
    snap_f, snap_chunks, target_f, ref_target, site_batch = job
    gen = _W["gen"]
    g = _W["g"]
    st = _W["st"]
    pads = _W["pads"]

    verified_sites = []
    for site in site_batch:
        good_opts = []
        seen_dr = set()
        for opt in site["options"]:
            sf = opt["start_frame"]
            rlen = opt["replace_len"]
            new_p = [GamePad(b, sx, sy) for (b, sx, sy) in opt["new_pads"]]
            jc.restore_mutable(gen, g, snap_chunks)
            st.refresh_base()
            for k in range(snap_f, sf):
                g.step_game(pads[k])
            for p in new_p:
                g.step_game(p)
            for k in range(sf + rlen, target_f):
                g.step_game(pads[k])

            if (st.level != ref_target["level"]
                or st.area != ref_target["area"]
                or st.stars != ref_target["stars"]
                or st.save_flags != ref_target["sf"]
                or st.course_stars != ref_target["cs"]):
                continue
            p = st.pos
            rp = ref_target["pos"]
            ed = ((p[0] - rp[0]) ** 2 + (p[1] - rp[1]) ** 2 + (p[2] - rp[2]) ** 2) ** 0.5
            if not ed <= 1.0:
                continue
            dr = rng_distance(ref_target["rng"], st.rng)
            if dr is None or dr == 0 or dr in seen_dr:
                continue
            seen_dr.add(dr)
            good_opts.append({
                "label": opt["label"],
                "kind": opt["kind"],
                "viewer_penalty": opt["viewer_penalty"],
                "base_pads": opt["base_pads"],
                "cost_frames": opt["cost_frames"],
                "delta_rng": int(dr),
                "delta_rng_local": int(opt["delta_rng_local"]),
                "amplified": bool(int(dr) != int(opt["delta_rng_local"])),
                "start_frame": sf,
                "replace_len": rlen,
                "new_pads": opt["new_pads"],
                "end_dist": ed,
                "nonlinear": False,  # updated by pairwise additivity check below
            })
        if good_opts:
            site_out = dict(site)
            site_out["options"] = good_opts
            verified_sites.append(site_out)
    return verified_sites


def _check_pairwise(job):
    """Test pairwise additivity of two sites (A, B) at target_frame."""
    snap_f, snap_chunks, target_f, ref_target, pairs = job
    gen = _W["gen"]
    g = _W["g"]
    st = _W["st"]
    pads = _W["pads"]

    out = []
    for (id_a, opt_a, id_b, opt_b) in pairs:
        # Ensure sorted by start_frame and non-overlapping
        if opt_a["start_frame"] > opt_b["start_frame"]:
            id_a, opt_a, id_b, opt_b = id_b, opt_b, id_a, opt_a
        if opt_a["start_frame"] + opt_a["replace_len"] > opt_b["start_frame"]:
            continue
        jc.restore_mutable(gen, g, snap_chunks)
        st.refresh_base()
        # Apply A then B
        sfa, rla = opt_a["start_frame"], opt_a["replace_len"]
        sfb, rlb = opt_b["start_frame"], opt_b["replace_len"]
        for k in range(snap_f, sfa):
            g.step_game(pads[k])
        for b, sx, sy in opt_a["new_pads"]:
            g.step_game(GamePad(b, sx, sy))
        for k in range(sfa + rla, sfb):
            g.step_game(pads[k])
        for b, sx, sy in opt_b["new_pads"]:
            g.step_game(GamePad(b, sx, sy))
        for k in range(sfb + rlb, target_f):
            g.step_game(pads[k])

        ok_state = (
            st.level == ref_target["level"]
            and st.area == ref_target["area"]
            and st.stars == ref_target["stars"]
            and st.save_flags == ref_target["sf"]
            and st.course_stars == ref_target["cs"]
        )
        p = st.pos
        rp = ref_target["pos"]
        ed = ((p[0] - rp[0]) ** 2 + (p[1] - rp[1]) ** 2 + (p[2] - rp[2]) ** 2) ** 0.5 if ok_state else 9999.0
        dr_ab = rng_distance(ref_target["rng"], st.rng) if ok_state else None
        exp_ab = (opt_a["delta_rng"] + opt_b["delta_rng"]) % RNG_CYCLE_LEN
        additive = bool(ok_state and ed <= 1.0 and dr_ab == exp_ab)
        out.append({
            "a": id_a, "b": id_b, "ok": bool(ok_state and ed <= 1.0),
            "ed": round(ed, 4), "actual_dr": dr_ab, "expected_dr": exp_ab, "additive": additive,
        })
    return out


def mine_bank(rom_tag, seed_m64, target_frame, lookback, target_visit, step, workers, out_path, include_delay=True):
    if rom_tag not in ("jp", "us") or min(lookback, step, workers) <= 0:
        raise ValueError("expected jp/us ROM and positive lookback, step and workers")
    _load_core()
    t0 = time.time()
    rom_path = jc.JP_ROM if rom_tag == "jp" else jc.US_ROM
    addr = jc.JP if rom_tag == "jp" else jc.US
    _, pads = jc.load_m64(seed_m64)
    if target_frame is None:
        target_frame = len(pads)
    if not 0 < target_frame <= len(pads):
        raise ValueError("target frame must be within the movie")
    start_f = max(0, target_frame - lookback)
    pads_tup = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads[:target_frame + CAMERA_COOLDOWN]]

    target_label = f"V{target_visit:03d}" if target_visit >= 0 else "custom"
    print(f"\n=== Mining [{rom_tag.upper()}] {os.path.basename(seed_m64)} window=[{start_f}..{target_frame}] (target {target_label}, step={step}) ===", flush=True)

    # Stream once from 0..target_frame, detecting every level/area transition (natural warp-reset boundaries!)
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)

    segments = []
    cur_seg = None
    prev_lv = -1
    prev_area = -1
    ref_target = None

    for f in range(target_frame):
        if f >= start_f:
            lv, ar = st.level, st.area
            if cur_seg is None or lv != prev_lv or ar != prev_area:
                if cur_seg is not None:
                    # Capture exact state right after level transition (or end of segment)
                    cur_seg["end_f"] = f
                    cur_seg["ref_end"] = {
                        "level": lv, "area": ar, "stars": st.stars,
                        "sf": st.save_flags, "cs": st.course_stars,
                        "pos": st.pos, "rng": st.rng,
                    }
                    segments.append(cur_seg)
                tag = f"L{lv}A{ar}_f{f}"
                cur_seg = {
                    "tag": tag, "level": lv, "area": ar, "start_f": f,
                    "visit_idx": target_visit - 1,  # updated below if known
                    "chunks": jc.dump_mutable(gen, g),
                }
            prev_lv, prev_area = lv, ar
        g.step_game(pads[f])

    # Close final segment at target_frame
    ref_target = {
        "level": st.level, "area": st.area, "stars": st.stars,
        "sf": st.save_flags, "cs": st.course_stars,
        "pos": st.pos, "rng": st.rng, "gt": st.gt,
    }
    if cur_seg is not None:
        cur_seg["end_f"] = target_frame
        cur_seg["ref_end"] = ref_target
        segments.append(cur_seg)

    earliest_snap_f = segments[0]["start_f"]
    earliest_snap_chunks = segments[0]["chunks"]

    print(f"  Streamed to f={target_frame} in {time.time()-t0:.1f}s | target L{ref_target['level']}A{ref_target['area']} {ref_target['stars']}★ rng=0x{ref_target['rng']:04x} (idx={RNG_INDEX.get(ref_target['rng'])}) | {len(segments)} segments", flush=True)

    # Sample every segment, including short checkpoint-scoped windows.
    probe_jobs = []
    for si, seg in enumerate(segments):
        # Sample frames across the segment (more densely on short hub segments!)
        seg_step = max(3, step // 2) if seg["level"] in (6, 16, 26) else step
        frames = list(range(seg["start_f"], seg["end_f"], seg_step))
        # Split into 2 chunks if large for load balancing across 4 workers
        chunk_sz = max(12, (len(frames) + workers - 1) // workers)
        for ci in range(0, len(frames), chunk_sz):
            sub_f = frames[ci:ci + chunk_sz]
            if not sub_f:
                continue
            probe_jobs.append((
                seg["start_f"], seg["chunks"], sub_f, seg["end_f"], seg["ref_end"],
                {"tag": seg["tag"], "visit_idx": target_visit - max(1, len(segments) - si)},
                include_delay,
            ))

    t1 = time.time()
    with mp.get_context("spawn").Pool(workers, initializer=_init_worker, initargs=(rom_path, rom_tag, pads_tup)) as pool:
        raw_lists = pool.map(_probe_chunk, probe_jobs)
        raw_hits = [h for lst in raw_lists for h in lst]
        print(f"  Stage 1 local-reset screening: {len(raw_hits)} candidate sites in {time.time()-t1:.1f}s", flush=True)

        # Space out sites by >= 6 frames; prioritize 0f sites (cap at 48 for >=20+ verified 0f sites!)
        raw_hits.sort(key=lambda s: (s["options"][0]["cost_frames"], s["options"][0]["viewer_penalty"], s["frame"]))
        selected = []
        used_frames = []
        for h in raw_hits:
            if h["options"][0]["cost_frames"] > 0:
                continue
            if all(abs(h["frame"] - uf) >= 6 for uf in used_frames):
                selected.append(h)
                used_frames.append(h["frame"])
            if len(selected) >= 48:
                break
        n_delay = 0
        for h in raw_hits:
            if h["options"][0]["cost_frames"] == 0:
                continue
            if all(abs(h["frame"] - uf) >= 24 for uf in used_frames):
                selected.append(h)
                used_frames.append(h["frame"])
                n_delay += 1
            if n_delay >= 8:
                break

        # Stage 2: Verify every selected site ALL THE WAY to target_frame!
        t2 = time.time()
        batches = [selected[i::workers] for i in range(workers)]
        v_jobs = [(earliest_snap_f, earliest_snap_chunks, target_frame, ref_target, b) for b in batches if b]
        v_lists = pool.map(_verify_to_target, v_jobs)
        verified = sorted([s for lst in v_lists for s in lst], key=lambda s: s["frame"])
        n_0f = sum(1 for s in verified if any(o["cost_frames"] == 0 for o in s["options"]))
        print(f"  Stage 2 end-to-end verified: {len(verified)} sites ({n_0f} at 0f cost!) in {time.time()-t2:.1f}s", flush=True)

        # Stage 3: Empirical pairwise additivity test across up to 28 representative pairs!
        t3 = time.time()
        zero_sites = [s for s in verified if s["options"][0]["cost_frames"] == 0]
        pairs = []
        # Test cross-segment pairs AND within-segment pairs
        for i in range(min(len(zero_sites), 14)):
            for j in range(i + 1, min(len(zero_sites), 14)):
                if len(pairs) >= 32:
                    break
                sa, sb = zero_sites[i], zero_sites[j]
                if sb["frame"] - sa["frame"] >= 40:
                    pairs.append((sa["site_id"], sa["options"][0], sb["site_id"], sb["options"][0]))
            if len(pairs) >= 32:
                break

        pair_batches = [pairs[i::workers] for i in range(workers)]
        p_jobs = [(earliest_snap_f, earliest_snap_chunks, target_frame, ref_target, pb) for pb in pair_batches if pb]
        p_res = [r for lst in pool.map(_check_pairwise, p_jobs) for r in lst]

    # Mark nonlinear sites if any pair involving them was non-additive!
    nonlin_ids = set()
    add_ok = 0
    phys_ok = 0
    for pr in p_res:
        if pr["ok"]:
            phys_ok += 1
        if pr["additive"]:
            add_ok += 1
        else:
            nonlin_ids.add(pr["a"])
            nonlin_ids.add(pr["b"])

    for s in verified:
        is_nl = (s["site_id"] in nonlin_ids) or any(o.get("amplified") for o in s["options"])
        for o in s["options"]:
            o["nonlinear"] = is_nl

    kind_counts = {}
    for s in verified:
        for o in s["options"]:
            if o["cost_frames"] == 0:
                k = s["kind"]
                kind_counts[k] = kind_counts.get(k, 0) + 1
                break

    stats = {
        "total_sites": len(verified),
        "zero_frame_sites": n_0f,
        "delay_sites": len(verified) - n_0f,
        "unique_0f_deltas": len({o["delta_rng"] for s in verified for o in s["options"] if o["cost_frames"] == 0}),
        "pairwise_tested": len(p_res),
        "pairwise_phys_preserved": phys_ok,
        "pairwise_exact_additive": add_ok,
        "zero_frame_by_kind": kind_counts,
        "elapsed_sec": round(time.time() - t0, 1),
    }
    print(f"  Stage 3 pairwise additivity: {add_ok}/{len(p_res)} exact additive ({phys_ok}/{len(p_res)} preserved end_dist<=1u) | total {stats['elapsed_sec']}s", flush=True)

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "rom": rom_tag,
        "seed_m64": str(seed_m64),
        "target_visit": target_visit,
        "target_frame": target_frame,
        "window_start_frame": earliest_snap_f,
        "base_rng": ref_target["rng"],
        "base_rng_hex": f"0x{ref_target['rng']:04x}",
        "base_rng_idx": RNG_INDEX.get(ref_target["rng"]),
        "base_gt": ref_target["gt"],
        "stats": stats,
        "pairwise_samples": p_res[:20],
        "sites": verified,
    }
    with open(out_path, "w") as fp:
        json.dump(payload, fp, indent=2)
    print(f"  Saved: {out_path}", flush=True)
    return payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="all", choices=["all", "jp_v057", "jp_v094", "jp_v101", "us_multi"])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--step", type=int, default=12)
    ap.add_argument("--seed-m64")
    ap.add_argument("--target-frame", type=int, help="Frame after this many input samples (default: movie end)")
    ap.add_argument("--lookback", type=int)
    ap.add_argument("--out")
    ap.add_argument("--rom", choices=("jp", "us"))
    args = ap.parse_args()
    if any(v is not None for v in (args.seed_m64, args.target_frame, args.lookback, args.out, args.rom)):
        if not args.seed_m64 or not args.out or not args.rom:
            ap.error("custom mining requires --seed-m64, --rom and --out")
        mine_bank(args.rom, args.seed_m64, args.target_frame,
                  args.lookback if args.lookback is not None else 2400,
                  -1, args.step, args.workers, args.out, include_delay=False)
        return

    _load_core()
    if args.preset in ("all", "jp_v057"):
        mine_bank("jp", os.path.join(BASE, "runs/jp120_v057_seed.m64"),
                  target_frame=None, lookback=8500, target_visit=57, step=args.step, workers=args.workers,
                  out_path=os.path.join(OUT_DIR, "bank_jp_v057.json"))

    if args.preset in ("all", "jp_v094"):
        mine_bank("jp", os.path.join(BASE, "tools/jp_port/chain_v58/stuck_v094_seed.m64"),
                  target_frame=None, lookback=8500, target_visit=94, step=args.step, workers=args.workers,
                  out_path=os.path.join(OUT_DIR, "bank_jp_v094.json"))

    if args.preset in ("all", "jp_v101"):
        mine_bank("jp", os.path.join(BASE, "tools/jp_port/chain_v58/stuck_v101_seed.m64"),
                  target_frame=None, lookback=7000, target_visit=101, step=args.step, workers=args.workers,
                  out_path=os.path.join(OUT_DIR, "bank_jp_v101.json"))

    if args.preset in ("all", "us_multi"):
        # Mine US 7310M preceding windows for V014 WF, V026 BBH, V057 SSL, V070 TTM, V094 RR, V101 TTC
        sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
        combined_sites = []
        us_summaries = {}
        for tv, lb in [(14, 2400), (26, 2200), (57, 3600), (70, 2200), (94, 3000), (101, 2600)]:
            ef = sr[tv]["entry_frame"]
            p = mine_bank("us", jc.US_M64, target_frame=ef, lookback=lb, target_visit=tv,
                          step=args.step, workers=args.workers,
                          out_path=os.path.join(OUT_DIR, f"bank_us_v{tv:03d}.json"))
            us_summaries[f"V{tv:03d}"] = p["stats"]
            for s in p["sites"]:
                s2 = dict(s)
                s2["target_visit"] = tv
                combined_sites.append(s2)
        bank_path = os.path.join(OUT_DIR, "bank.json")
        with open(bank_path, "w") as fp:
            json.dump({
                "rom": "us",
                "seed_m64": jc.US_M64,
                "per_target_stats": us_summaries,
                "total_sites": len(combined_sites),
                "total_0f_sites": sum(1 for s in combined_sites if any(o["cost_frames"] == 0 for o in s["options"])),
                "sites": combined_sites,
            }, fp, indent=2)
        print(f"\n=== Wrote combined US toggle bank: {bank_path} ({len(combined_sites)} sites) ===")


if __name__ == "__main__":
    main()
