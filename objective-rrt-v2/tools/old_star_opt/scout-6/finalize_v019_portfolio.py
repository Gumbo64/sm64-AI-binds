#!/usr/bin/env python3
"""1. Extract node=4454 (27,950f) from runs/old_star_opt/scout-6/summit_speedup/ and verify + append V022.
2. Also test clean grab-coin-#100-first (at f=27,390, ZERO knockback!) -> 22* -> Koopa DIALOG_007 -> 23*@6.1!
3. Save the fastest verified Visit 1 + V022 to runs/old_star_opt/scout-6/v019_opt.m64 (and keep portfolio variants per #211!).
"""
import math
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def extract_tree_node(run_dir: Path, target_node: int):
    data = (run_dir / "tree.bin").read_bytes()
    off = 0
    (count,) = struct.unpack_from("<I", data, off); off += 4
    parents, chunks = [], []
    for _ in range(count):
        parent, n = struct.unpack_from("<iI", data, off); off += 8
        raw = data[off : off + 4 * n]; off += 4 * n
        parents.append(parent); chunks.append(raw)
    chain = []
    cur = target_node
    while cur >= 0:
        chain.append(chunks[cur]); cur = parents[cur]
    chain.reverse()
    raw = b"".join(chain)
    pads = []
    for i in range(0, len(raw), 4):
        b, sx, sy = struct.unpack_from(">Hbb", raw, i)
        pads.append(GamePad(b, sx, sy))
    return pads


def test_clean_c100_first(jp_gen, base_pads):
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    pads = list(base_pads)
    for p in pads: g.step_game(p)

    def steer_toward(world_ang, btn=0, mag=127):
        cam = jc.read_i16(sj.base, sj.A["gLakituState"] + jc.LAKITU_yaw)
        rel = ((world_ang - (cam + 32768) + 32768) % 65536) - 32768
        rad = rel * (2.0 * math.pi / 65536.0)
        return GamePad(
            btn,
            max(-127, min(127, int(round(-mag * math.sin(rad))))),
            max(-127, min(127, int(round(mag * math.cos(rad))))),
        )

    def yaw_to(tx, tz):
        return int(round(math.atan2(tx - sj.pos[0], tz - sj.pos[2]) * 32768.0 / math.pi))

    def step(p):
        g.step_game(p); pads.append(p)

    prev_btn = 0
    grabbed = False
    ev = {}
    for f in range(660):
        cur_f = len(pads)
        if sj.level == 6 and sj.area == 1 and sj.stars >= 23 and sj.action == 0x1926:
            return True, pads, sj.stars, sj.course_stars[0], ev
        if sj.coins >= 100 and "c100" not in ev: ev["c100"] = cur_f
        if sj.stars >= 22 and "s22" not in ev: ev["s22"] = cur_f
        if sj.stars >= 23 and "s23" not in ev: ev["s23"] = cur_f
        if sj.dialog == 7 and "dlg7" not in ev: ev["dlg7"] = cur_f

        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001305, 0x00001302, 0x00001307) or sj.menu_mode != -1:
            btn = 0x8000 if prev_btn == 0 else 0
            step(GamePad(btn, 0, 0)); prev_btn = btn
            continue

        objs = jc.scan_jp_objects(sj)
        stars = [o for o in objs if o["bhv"] in jc.JP_STAR_BEHAVIORS and o["pos"][1] > 3800]
        s100 = [o for o in stars if o["star_idx"] == 6]
        s2 = [o for o in stars if o["star_idx"] == 1]

        if sj.stars >= 22:
            if s2:
                st_o = s2[0]
                d = math.hypot(st_o["pos"][0] - sj.pos[0], st_o["pos"][2] - sj.pos[2])
                btn = 0x8000 if (d < 160 and st_o["pos"][1] > sj.pos[1] + 40 and prev_btn == 0) else 0
                step(steer_toward(yaw_to(st_o["pos"][0], st_o["pos"][2]), btn=btn)); prev_btn = btn
            else:
                step(steer_toward(yaw_to(3169, -4355))); prev_btn = 0
            continue

        if sj.coins >= 100 and s100:
            st_o = s100[0]
            d = math.hypot(st_o["pos"][0] - sj.pos[0], st_o["pos"][2] - sj.pos[2])
            btn = 0x8000 if (d < 160 and st_o["pos"][1] > sj.pos[1] + 40 and prev_btn == 0) else 0
            step(steer_toward(yaw_to(st_o["pos"][0], st_o["pos"][2]), btn=btn)); prev_btn = btn
            continue

        coins = [o for o in objs if o["interact_type"] == 0x10 and o["pos"][1] > 4100 and o["pos"][0] > 1000]
        if coins:
            cx, cy, cz = coins[0]["pos"]
            if "coin" not in ev: ev["coin"] = (cur_f, round(cx), round(cz))
            d = math.hypot(cx - sj.pos[0], cz - sj.pos[2])
            btn = 0x8000 if (d < 120 and cy > sj.pos[1] + 50 and prev_btn == 0) else 0
            step(steer_toward(yaw_to(cx, cz), btn=btn)); prev_btn = btn
            continue

        if sj.action == 0x383:
            grabbed = True
        if grabbed:
            # Stay at (3680, -3850) OUTSIDE Koopa's dialog zone so we grab coin #100 cleanly with ZERO knockback!
            step(steer_toward(yaw_to(3650, -3860), mag=80)); prev_btn = 0
            continue

        bobs = [o for o in objs if o["bhv"] == 0x7f7c90 and o["pos"][1] > 4100]
        if bobs:
            bx, _, bz = bobs[0]["pos"]
            d = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
            btn = 0x4000 if (d < 130 and prev_btn == 0) else 0
            step(steer_toward(yaw_to(bx, bz), btn=btn, mag=50 if d < 160 else 127)); prev_btn = btn
        else:
            step(GamePad(0, 0, 0)); prev_btn = 0
    return False, pads, sj.stars, sj.course_stars[0], ev


def finalize_and_verify(jp_gen, us_gen, jp_hdr, v1_pads, out_m64: Path, label: str):
    # Trim to exact first frame in 6.1 (23*, act=0x1926)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    first_61 = None
    for i, p in enumerate(v1_pads):
        g.step_game(p)
        if sj.level == 6 and sj.area == 1 and sj.stars == 23 and sj.action == 0x1926 and first_61 is None:
            first_61 = i + 1
            break
    if first_61 is None or sj.course_stars[0] != 0x63:
        print(f"  [{label}] Visit 1 INVALID: first_61={first_61} st={sj.stars} cs={sj.course_stars[0]:#04x}", flush=True)
        return None
    v1_pads = list(v1_pads[:first_61])
    v1_len = len(v1_pads)

    # Append verbatim 7310M V022 (BoB:S5 -> 24* @ 6.1)!
    _, us_pads = jc.load_m64(jc.US_M64)
    g_us = us_gen.create_game()
    for f in range(28268): g_us.step_game(us_pads[f])
    ls = jc.LockstepSession(g_us, 28268, g, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(1300):
        ls.step_once()
        if sj.level == 6 and sj.area == 1 and sj.stars >= 24 and sj.action == 0x1926:
            break
        if ls.u_idx >= 29316:
            break
    full_pads = list(v1_pads) + list(ls.jp_pads)
    jc.save_m64(str(out_m64), jp_hdr, full_pads)

    # Full Frame-0 continuous verification!
    _, v18_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v018.m64"))
    prefix_ok = all(
        full_pads[i].button == v18_pads[i].button
        and full_pads[i].stick_x == v18_pads[i].stick_x
        and full_pads[i].stick_y == v18_pads[i].stick_y
        for i in range(len(v18_pads))
    )
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    for p in full_pads: gv.step_game(p)
    v1_dur = v1_len - len(v18_pads)
    v2_dur = len(ls.jp_pads)
    total_dur = len(full_pads) - len(v18_pads)
    hdr_crc = struct.unpack_from("<I", jp_hdr, 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", jp_hdr, 0xE8)[0]
    print(f"\n============================================================", flush=True)
    print(f"*** [{label}] FRAME-0 VERIFIED: {out_m64.name} ***", flush=True)
    print(f"  Visit 1 (V019 BoB:100c+S2 -> 23★): {v1_len}f (dur={v1_dur}f vs US 2769f -> DELTA = {v1_dur-2769:+d}f!!)", flush=True)
    print(f"  Visit 2 (V022 BoB:S5      -> 24★): +{v2_dur}f (vs US 1048f -> DELTA = {v2_dur-1048:+d}f!!)", flush=True)
    print(f"  COMBINED V019+V022: dur={total_dur}f (vs US 3817f -> COMBINED DELTA = {total_dur-3817:+d}f!!)", flush=True)
    print(f"  VS PASS-1 chain/v019.m64 (40,281f, dur=15,357f): TOTAL len={len(full_pads)} -> SAVED {40281-len(full_pads)}f!!", flush=True)
    print(f"  header: crc={hdr_crc:#010x} country={hdr_cc:#06x} prefix_match({len(v18_pads)})={prefix_ok}", flush=True)
    print(f"  exit: lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={sv.course_stars[0]:#04x} (expect 0x73) sf={sv.save_flags:#x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print(f"============================================================", flush=True)
    return len(full_pads) if (prefix_ok and sv.level == 6 and sv.area == 1 and sv.stars == 24 and sv.course_stars[0] == 0x73) else None


def main():
    jp_hdr, base_pads = jc.load_m64(str(OUT_TOOLS / "v019_7310m_summit_99c_LEGAL.m64"))
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)

    best_len = 999999
    best_path = None

    # Candidate A: speedup node=4454 (27,950f!)
    nd_pads = extract_tree_node(OUT_RUNS / "summit_speedup", 4454)
    p_a = OUT_RUNS / "v019_opt_7310m_speedup.m64"
    la = finalize_and_verify(jp_gen, us_gen, jp_hdr, nd_pads, p_a, "Speedup_node4454")
    if la and la < best_len:
        best_len, best_path = la, p_a

    # Candidate B: clean c100-first (ZERO knockback!)
    ok, c_pads, st, cs, ev = test_clean_c100_first(jp_gen, base_pads)
    print(f"Clean c100-first: ok={ok} len={len(c_pads)} st={st} cs={cs:#04x} ev={ev}", flush=True)
    if ok and cs == 0x63:
        p_b = OUT_RUNS / "v019_opt_7310m_c100first.m64"
        lb = finalize_and_verify(jp_gen, us_gen, jp_hdr, c_pads, p_b, "Clean_c100first")
        if lb and lb < best_len:
            best_len, best_path = lb, p_b

    # Candidate C: preserve our 100% RNG-free OPT #1 (35,105f, 5,176f saved) in the portfolio!
    v1_rng_free = OUT_TOOLS / "v019_visit1_23s_opt1.m64"
    if v1_rng_free.exists():
        _, rf_pads = jc.load_m64(str(v1_rng_free))
        finalize_and_verify(jp_gen, us_gen, jp_hdr, rf_pads, OUT_RUNS / "v019_opt_rng_free.m64", "RNG_Free_Opt1")

    if best_path is not None:
        shutil.copy2(str(best_path), str(OUT_RUNS / "v019_opt.m64"))
        print(f"\nCopied BEST ({best_path.name}, len={best_len}) -> runs/old_star_opt/scout-6/v019_opt.m64!", flush=True)


if __name__ == "__main__":
    main()
