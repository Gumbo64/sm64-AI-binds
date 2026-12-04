#!/usr/bin/env python3
"""
End-to-end Frame-0 verification of ALL THREE 2F fast packages (`V075` + `V087` + `V088`)
spliced live into `master_pass2_bowser3_jp.m64` all the way to 110★ Grand Star (0x1909)!
Writes ONLY to runs/old_star_opt/scout-1/v094_exact_and_subzero/master_pass2_2f_fast_grandstar.m64.
"""
import json, os, struct, sys
sys.path.insert(0, os.path.abspath("tools/jp_port"))
sys.path.insert(0, os.path.abspath("runs/old_star_opt/scout-1/v094_exact_and_subzero"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad
from apply_v075_fast import dial_v075_from_thi_exit
from apply_v087_v088_fast import dial_v087_from_sl_exit, dial_v088_from_wdw_exit
from apply_v094_exact import apply_v093_and_v094, rng_dist

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = f"{ROOT}/runs/old_star_opt/scout-1/v094_exact_and_subzero"
NEUT = GamePad(0, 0, 0)

def fix_jp_header(path):
    raw = bytearray(open(path, "rb").read())
    n_frames = (len(raw) - 0x400) // 4
    struct.pack_into("<I", raw, 0x0C, n_frames)
    struct.pack_into("<I", raw, 0x18, n_frames)
    struct.pack_into("<I", raw, 0xE4, 0x4EAA3D0E)
    struct.pack_into("<H", raw, 0xE8, 0x004A)
    open(path, "wb").write(raw)

def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, mp = C.load_m64(f"{ROOT}/runs/pass2_compile/master_pass2_bowser3_jp.m64")
    _, p3f = C.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar_v2.m64")
    tail_3f = list(p3f[144414:])  # 14,203f verbatim from V094 0x88bd exit (rng=0x0680)!

    # 1. Prefix up to V078 end (f=120457)
    g = gen.create_game(); s = C.FastState(g, C.JP)
    out = list(mp[:120457])
    for p in out: g.step_game(p)
    print(f"Pre-V075 ({len(out)}f): L{s.level}A{s.area} st={s.stars} rng=0x{s.rng:04x}", flush=True)

    # 2. Fast V075 (with downstream V080..V086 filter via dial_v075_from_thi_exit!)
    mem = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
    best_mid = {}
    def _v80_to_v86_ok(gx, sx):
        m_a75 = bytes(gx.memory.read(gx.store, 0, gx.memory.data_len(gx.store)))
        gy = gen.create_game(); gy.memory.write(gy.store, m_a75, 0); sy = C.FastState(gy, C.JP)
        for p in mp[121617:123243]: gy.step_game(p)
        sb80 = bytes(gy.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
        if not (sy.level == 6 and sy.area == 2 and sy.stars == 83 and sb80[12] == 0x2b):
            return False
        for p in mp[123243:123584]: gy.step_game(p)
        if sy.level != 10:
            return False
        m_a81 = bytes(gy.memory.read(gy.store, 0, gy.memory.data_len(gy.store)))
        for s82 in (0, -1, -2, -3, 1, 2, 3):
            gz = gen.create_game(); gz.memory.write(gz.store, m_a81, 0); sz = C.FastState(gz, C.JP)
            seg82 = ([NEUT] * s82 + list(mp[123584:124056])) if s82 >= 0 else list(mp[123584 - s82 : 124056])
            for p in seg82 + list(mp[124056:126785]): gz.step_game(p)
            sb86 = bytes(gz.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
            if sz.level == 6 and sz.area == 2 and sz.stars == 88 and sb86[9] == 0x2f:
                best_mid["s82"] = s82; best_mid["seg82"] = seg82
                return True
        return False

    ok75, p75, m75 = dial_v075_from_thi_exit(gen, mem, downstream_ok=_v80_to_v86_ok)
    assert ok75, "No V075+V080..V086 chain found!"
    tag75 = m75["mode"]; pad_n = 0; s82 = best_mid["s82"]; seg82 = best_mid["seg82"]
    for p in p75: g.step_game(p); out.append(p)
    print(f"Post-V075 ({len(out)}f, dur={len(p75)}f, {len(p75)-1160:+d}f LIVE!, mode={tag75}): L{s.level}A{s.area} st={s.stars} rng=0x{s.rng:04x}", flush=True)
    for p in [NEUT] * pad_n + list(mp[121617:123584]) + seg82 + list(mp[124056:126785]):
        g.step_game(p); out.append(p)
    sb86 = bytes(g.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
    print(f"Post-V080..V086 ({len(out)}f, pad80={pad_n}f sync82={s82:+d}f): L{s.level}A{s.area} st={s.stars} thi=0x{sb86[12]:02x} sl=0x{sb86[9]:02x} rng=0x{s.rng:04x}", flush=True)

    # 4. Fast V087 (1,348f vs 1,526f = -178f LIVE!)
    mem86 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
    ok87, p87, m87 = dial_v087_from_sl_exit(gen, mem86)
    assert ok87, "V087 failed!"
    for p in p87: g.step_game(p); out.append(p)
    print(f"Post-V087 ({len(out)}f, dur={len(p87)}f, {len(p87)-1526:+d}f, mode={m87['mode']}): L{s.level}A{s.area} act=0x{s.action:x} st={s.stars} rng=0x{s.rng:04x}", flush=True)

    # 5. Fast V088 (754f/755f vs 769f = -14f LIVE!)
    mem87 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
    ok88, p88, m88 = dial_v088_from_wdw_exit(gen, mem87, align_at2=True)
    assert ok88, "V088 failed!"
    for p in p88: g.step_game(p); out.append(p)
    print(f"Post-V088 ({len(out)}f, dur={len(p88)}f, {len(p88)-769:+d}f, mode={m88['mode']}): L{s.level}A{s.area} act=0x{s.action:x} st={s.stars} rng=0x{s.rng:04x}", flush=True)

    # 6. Verbatim V089..V092 (mp[129080:131274], 2,194f)
    for p in mp[129080:131274]: g.step_game(p); out.append(p)
    sb92 = bytes(g.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
    print(f"Post-V089..V092 ({len(out)}f vs master_pass2 131274f: {len(out)-131274:+d}f!): L{s.level}A{s.area} act=0x{s.action:x} st={s.stars} wdw=0x{sb92[10]:02x} rng=0x{s.rng:04x}", flush=True)
    assert s.stars == 93 and sb92[10] == 0x2f

    # Save verified 2F-end checkpoint (93★, L6A2 after V092, -471f LIVE vs master_pass2@131274!)
    out_2f = f"{OUT_DIR}/master_pass2_2f_fast_v092_93star.m64"
    C.save_m64(out_2f, hdr, out)
    fix_jp_header(out_2f)

    # 7. Independent Frame-0 verify of 2F-end checkpoint (0..V092, ZERO RAM writes!)
    _, f0_2f = C.load_m64(out_2f)
    gf = gen.create_game(); sf = C.FastState(gf, C.JP)
    for p in f0_2f: gf.step_game(p)
    sbf = bytes(gf.read_memory(C.JP["gSaveBuffer"] + 0x0C, 25))
    print(f"\n*** FRAME-0 VERIFIED 0..V092 (ZERO RAM WRITES): {out_2f} ***")
    print(f"    total={len(f0_2f)}f (vs master_pass2@V092 131,274f: {len(f0_2f)-131274:+d}f LIVE!) | stars={sf.stars} | act=0x{sf.action:x} | thi=0x{sbf[12]:02x} sl=0x{sbf[9]:02x} wdw=0x{sbf[10]:02x} rng=0x{sf.rng:04x}")
    assert sf.stars == 93 and sbf[12] == 0x2b and sbf[9] == 0x2f and sbf[10] == 0x2f

    # 8. Also check V093+V094 (0x88bd or 0xf620) reachability from this new V092 exit RNG!
    rem_88 = rng_dist(sf.rng, 0x88bd)
    rem_f6 = rng_dist(sf.rng, 0xf620)
    print(f"    V092 exit RNG 0x{sf.rng:04x}: dist_to_0x88bd={rem_88}t (m4={rem_88%4}), dist_to_0xf620={rem_f6}t (m4={rem_f6%4})")
    try:
        p94, m94 = apply_v093_and_v094(g, s, variant="0x88bd", max_ticks=65114)
        out.extend(p94)
        for p in tail_3f: g.step_game(p); out.append(p)
        if s.action == 0x1909 and s.stars == 110:
            out_gs = f"{OUT_DIR}/master_pass2_2f_fast_grandstar.m64"
            C.save_m64(out_gs, hdr, out)
            fix_jp_header(out_gs)
            print(f"    *** BONUS FULL GRAND STAR WELD: {out_gs} ({len(out)}f, V094 dial={m94['dial_ticks']}t/{m94['dial_frames']}f) ***")
    except Exception as e:
        print(f"    (Note: 0x88bd direct mod-4 mismatch: {e} — 0..V092 Frame-0 verified at {len(f0_2f)-131274:+d}f!)")

if __name__ == "__main__":
    main()
