#!/usr/bin/env python3
"""2F Sub-Zero Save Bank Harvester (1T nice -n 10, baserom.jp.z64, ZERO RAM edits).

Runs targeted `atlas_search --mode speedup --load-m64` bursts on clean 2F single-star visits
from `tools/jp_port/chain/vXXX.m64`, then independently verifies:
  1. Exact Frame-0 JP WASM replay + exact prefix match with `chain/v{V-1}.m64`
  2. Exact target star bit collected + clean L6A1/L6A2 exit (`0x1926/0x1928/0x192b/0x192d`)
  3. Strict `#211` invariance: 10/10 RNG, 10/10 GT, 10/10 RNG+GT (30/30 trials!) at `prev_f`
  4. Strictly sub-zero (< 0f vs 2021 US 7310M!) -> saves to `runs/old_star_opt/scout-1/v094_exact_and_subzero/`
"""
import json, os, shutil, struct, subprocess, sys, time
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
OUT_DIR = f'{ROOT}/runs/old_star_opt/scout-1/v094_exact_and_subzero'
WORK_ROOT = f'{ROOT}/runs/scout_scout-1_2f_subzero'
ATLAS_BIN = f'{ROOT}/target/release/atlas_search'
BASE_ATLAS = f'{ROOT}/oss2/atlases/star120_jp.json'
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(WORK_ROOT, exist_ok=True)

# Map course level -> star120_jp.json Stage names to keep (plus hub!)
STAGE_MAP = {
    20: ["Lobby_33to74", "Course_SA"],
    36: ["Lobby_33to74", "Upstairs_74to118", "Course_TTM", "Course_TTM_Slide", "Course_TTM_A3", "Course_TTM_A4"],
    13: ["Upstairs_74to118", "Course_THI_Huge", "Course_THI_Tiny", "Course_THI_Cave"],
    10: ["Upstairs_74to118", "Course_SL", "Course_SL_Igloo"],
    11: ["Upstairs_74to118", "Course_WDW", "Course_WDW_Town"],
}

def fix_jp_header(path):
    raw = bytearray(open(path, 'rb').read())
    n_frames = (len(raw) - 0x400) // 4
    struct.pack_into('<I', raw, 0x0C, n_frames)
    struct.pack_into('<I', raw, 0x18, n_frames)
    struct.pack_into('<I', raw, 0xE4, 0x4EAA3D0E)
    struct.pack_into('<H', raw, 0xE8, 0x004A)
    open(path, 'wb').write(raw)

def read_sb(g): return bytes(g.read_memory(C.JP['gSaveBuffer'] + 0x0C, 25))

def build_mini_atlas(v_idx: int, lvl: int, st_in: int, st_out: int, end_area: int, out_json: str):
    at = json.load(open(BASE_ATLAS))
    at["name"] = f"SubzeroV{v_idx:03d}JP"
    keep = set(STAGE_MAP[lvl])
    children = []
    for c in at["atlas"]["children"]:
        if c.get("kind") != "Stage":
            children.append(c)
        elif c.get("name") in keep:
            c2 = json.loads(json.dumps(c))
            p = c2.get("params", {})
            p["min_stars"] = st_in
            p["max_stars"] = st_out
            children.append(c2)
    children.append({
        "kind": "Stage",
        "name": f"Hub_Done_{st_out}",
        "params": {
            "level": 6,
            "area": end_area,
            "min_stars": st_out,
            "max_stars": st_out,
            "grid_log2": 9,
            "stage_bonus": 250,
        },
        "children": [],
    })
    at["atlas"]["children"] = children
    json.dump(at, open(out_json, "w"))

def verify_and_test_30(gen, m64_path, prev_pads, hdr_prev, crs_idx, star_bit, target_end_area, us_dur, chain_dur, out_m64):
    _, pads = C.load_m64(m64_path)
    n_prev = len(prev_pads)
    if len(pads) <= n_prev:
        return None
    if any((a.button, a.stick_x, a.stick_y) != (b.button, b.stick_x, b.stick_y) for a, b in zip(prev_pads, pads[:n_prev])):
        print("    [FAIL] Prefix mismatch!", flush=True)
        return None

    # Replay full Frame-0 JP WASM and find exact L6 exit (matching chain's exit action_timer=2 / 0x1928)
    g = gen.create_game(); sj = C.FastState(g, C.JP)
    for i in range(n_prev): g.step_game(pads[i])
    mem_prev = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
    st_in = sj.stars
    sb_in = read_sb(g)
    # Course byte index in gSaveBuffer+0x0C: crs 1..15 -> byte crs-1; SA(24) -> check gSaveBuffer!
    star_byte_idx = (crs_idx - 1) if 1 <= crs_idx <= 15 else None

    trim_end = None
    exit_act = None
    for i in range(n_prev, len(pads)):
        g.step_game(pads[i])
        got_star = (sj.stars >= st_in + 1)
        if star_byte_idx is not None:
            got_star = got_star and ((read_sb(g)[star_byte_idx] & star_bit) == star_bit)
        if got_star and sj.level == 6 and sj.area == target_end_area:
            if sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2:
                trim_end = i + 1; exit_act = sj.action; break
            elif sj.action == 0x1928:  # Death exit!
                trim_end = i + 1; exit_act = sj.action; break
    if trim_end is None:
        print(f"    [FAIL] Did not reach L6A{target_end_area} with target star (end L{sj.level}A{sj.area} st={sj.stars} act=0x{sj.action:x})", flush=True)
        return None

    visit_pads = pads[n_prev:trim_end]
    new_dur = len(visit_pads)
    delta_us = new_dur - us_dur
    saved_vs_chain = chain_dur - new_dur
    exit_rng = sj.rng
    print(f"    Frame-0 OK! dur={new_dur}f (US={us_dur}f, delta={delta_us:+d}f | saved_vs_chain={saved_vs_chain:+d}f) exit=L6A{target_end_area} act=0x{exit_act:x} rng=0x{exit_rng:04x}", flush=True)
    if delta_us >= 0:
        return {"dur": new_dur, "delta_us": delta_us, "saved": saved_vs_chain, "subzero": False}

    # Strict #211 30/30 RNG+GT Invariance Test at n_prev!
    rng_off = C.JP['gRandomSeed16']; gt_off = C.JP['gGlobalTimer']
    gt0 = struct.unpack_from('<I', mem_prev, gt_off)[0]
    test_rngs = [0x0000, 0x1357, 0x2468, 0x3579, 0x468a, 0x579b, 0x68ac, 0x79bd, 0x9bdf, 0xace0]
    rng_ok = gt_ok = both_ok = 0
    for idx_t in range(10):
        # 1) RNG only
        g2 = gen.create_game(); m = bytearray(mem_prev); struct.pack_into('<H', m, rng_off, test_rngs[idx_t])
        g2.memory.write(g2.store, bytes(m), 0); s2 = C.FastState(g2, C.JP)
        for p in visit_pads: g2.step_game(p)
        ok_r = (s2.level == 6 and s2.area == target_end_area and s2.stars >= st_in + 1 and (star_byte_idx is None or (read_sb(g2)[star_byte_idx] & star_bit) == star_bit))
        if ok_r: rng_ok += 1
        # 2) GT only
        g2 = gen.create_game(); m = bytearray(mem_prev); struct.pack_into('<I', m, gt_off, (gt0 + idx_t + 1) & 0xFFFFFFFF)
        g2.memory.write(g2.store, bytes(m), 0); s2 = C.FastState(g2, C.JP)
        for p in visit_pads: g2.step_game(p)
        ok_g = (s2.level == 6 and s2.area == target_end_area and s2.stars >= st_in + 1 and (star_byte_idx is None or (read_sb(g2)[star_byte_idx] & star_bit) == star_bit))
        if ok_g: gt_ok += 1
        # 3) RNG + GT
        g2 = gen.create_game(); m = bytearray(mem_prev)
        struct.pack_into('<H', m, rng_off, test_rngs[idx_t])
        struct.pack_into('<I', m, gt_off, (gt0 + (idx_t + 1) * 7) & 0xFFFFFFFF)
        g2.memory.write(g2.store, bytes(m), 0); s2 = C.FastState(g2, C.JP)
        for p in visit_pads: g2.step_game(p)
        ok_b = (s2.level == 6 and s2.area == target_end_area and s2.stars >= st_in + 1 and (star_byte_idx is None or (read_sb(g2)[star_byte_idx] & star_bit) == star_bit))
        if ok_b: both_ok += 1

    print(f"    #211 Invariance: RNG={rng_ok}/10 | GT={gt_ok}/10 | RNG+GT={both_ok}/10 (total {rng_ok+gt_ok+both_ok}/30)", flush=True)
    if rng_ok == 10 and gt_ok == 10 and both_ok == 10:
        C.save_m64(out_m64, hdr_prev, pads[:trim_end])
        fix_jp_header(out_m64)
        print(f"    *** SAVED 30/30 SUB-ZERO WINNER: {out_m64} ({delta_us:+d}f vs US!) ***", flush=True)
    return {
        "dur": new_dur, "delta_us": delta_us, "saved": saved_vs_chain, "subzero": True,
        "rng_ok": rng_ok, "gt_ok": gt_ok, "both_ok": both_ok, "exit_act": hex(exit_act),
        "exit_rng": f"0x{exit_rng:04x}", "out_m64": out_m64 if (rng_ok == 10 and gt_ok == 10 and both_ok == 10) else None,
    }

def main():
    rt = json.load(open(C.ROUTE_JSON))
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
    v_list = [int(x) for x in sys.argv[2:]] if len(sys.argv) > 2 else [78, 84, 86, 92]

    results = {}
    for v in v_list:
        vi = rt["visits"][v]
        lvl = vi["level"]; crs = vi["course"]; sidx = vi["stars_collected"][0]["star_idx"]
        label = f"{vi['level_name']}_{vi['stars_collected'][0]['star_label']}"
        us_dur = vi["exit_frame"] - rt["visits"][v-1]["exit_frame"]
        p_prev = f"{ROOT}/tools/jp_port/chain/v{v-1:03d}.m64"
        p_cur = f"{ROOT}/tools/jp_port/chain/v{v:03d}.m64"
        hdr_prev, prev_pads = C.load_m64(p_prev)
        _, cur_pads = C.load_m64(p_cur)
        n_prev = len(prev_pads)
        chain_dur = len(cur_pads) - n_prev
        target_end_area = 1 if lvl == 20 else 2

        # Read exact st_in at n_prev from JP WASM!
        g_chk = gen.create_game(); s_chk = C.FastState(g_chk, C.JP)
        for p in prev_pads: g_chk.step_game(p)
        st_in = int(s_chk.stars)
        st_out = st_in + 1

        wdir = f"{WORK_ROOT}/v{v:03d}_{label}"
        if os.path.exists(wdir): shutil.rmtree(wdir)
        os.makedirs(wdir, exist_ok=True)
        mini_at = f"{wdir}/atlas.json"
        best_m64 = f"{wdir}/best.m64"
        build_mini_atlas(v, lvl, st_in, st_out, target_end_area, mini_at)

        env = os.environ.copy()
        env["RAYON_NUM_THREADS"] = "1"
        env["OSS_SAVE_BUDGET_MB"] = "256"
        env["OSS_MAX_SAVE_MB"] = "256"
        env["OSS_ROM"] = C.JP_ROM
        env["OSS_TRIAL_FROM"] = str(n_prev)
        env["OSS_TRIAL_GOAL"] = f"stars:{st_out}@6.{target_end_area}"
        env["OSS_SPEED_FROM"] = str(n_prev)
        env["OSS_CORRIDOR"] = "0"
        env["OSS_SPEED_EXPLORE"] = "0.45"
        env["OBRRT_GEO"] = "1"

        mins = secs / 60.0
        cmd = ["nice", "-n", "10", ATLAS_BIN, mini_at, f"{mins:.2f}", "1",
               "--mode", "speedup", "--load-m64", p_cur, "--out", wdir, "--export-m64", best_m64]
        print(f"\n=== V{v:03d} {label} (st {st_in}->{st_out}, chain={chain_dur}f, US={us_dur}f, {secs:.0f}s 1T nice -n 10) ===", flush=True)
        t0 = time.time()
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=int(secs + 120))
        print(f"  atlas_search done in {time.time()-t0:.1f}s rc={proc.returncode}", flush=True)
        for ln in (proc.stdout or "").splitlines()[-6:]:
            print("   ", ln, flush=True)
        if proc.returncode != 0:
            print("  STDERR:", (proc.stderr or "")[-400:], flush=True)
            continue
        if not os.path.exists(best_m64):
            print("  No best.m64 exported.", flush=True)
            continue
        out_m64 = f"{OUT_DIR}/subzero_v{v:03d}_{label.lower()}.m64"
        res = verify_and_test_30(gen, best_m64, prev_pads, hdr_prev, crs, 1 << sidx, target_end_area, us_dur, chain_dur, out_m64)
        results[f"V{v:03d}_{label}"] = res

    print("\n=== SUMMARY ===")
    print(json.dumps(results, indent=2))

if __name__ == "__main__":
    main()
