#!/usr/bin/env python3
"""V018 (-36f) -> V019 (+110f) + V022 (+0f) CONTINUOUS WELD SEED FINDER!
Uses f=23,948 of scout-4/v018_opt.m64 (right before King Bob-omb's star grab in L9A1, where 20+ BoB
enemies/objects burn RNG every frame!) to harvest 200+ distinct legal V018 exits with df_kbb <= 16f,
then sweeps strict ascending total df = df_kbb + w_dlg5 <= 28f with early-abort after Post 1 & Post 5
to find the MINIMUM-df 99/99-coin summit seed directly welded to scout-4's V018 (-36f)!
"""
import random, sys, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

V18_M64 = ROOT / "runs/old_star_opt/scout-4/v018_opt.m64"
DF0_M64 = ROOT / "tools/old_star_opt/scout-6/v019_7310m_summit_90c_df0.m64"
OUT_SEED = ROOT / "tools/old_star_opt/scout-1/v018_v019_weld_99c_seed.m64"

def main():
    t0 = time.time()
    hdr18, p18 = jc.load_m64(str(V18_M64))
    _, p0 = jc.load_m64(str(DF0_M64))
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)

    # Snapshot right at f=23,948 of v018_opt (free in L9A1, 1f before jumping into King Bob-omb's star!)
    CUT_F = 23948
    for f in range(CUT_F):
        g.step_game(p18[f])
    snap_kbb = jc.dump_mutable(jp_gen, g)
    orig_kbb_tail = list(p18[CUT_F:])  # 118f -> L6A1 st=21 act=0x1926!

    # V019 df=0 prefix (L6A1 -> DIALOG_005 ins_f) and post-DIALOG_005 tail to summit!
    v19_pre = list(p0[24924:25397])   # 473f
    v19_post = list(p0[25397:])       # 1852f

    # Phase 1: Harvest 250+ distinct legal V018 exits (df_kbb <= 16f) at f=23,948!
    # Every wait frame w_kbb=0..16 AND every short dust/punch/skid/crouch before grabbing star gives a fresh exit RNG!
    v18_exits = []  # (df_kbb, exit_rng, kbb_tail)
    seen_exit = set()
    py_rng = random.Random(20261203)
    MAX_DF_KBB = 16

    # Deterministic pure waits first (w=0..16)
    for w in range(0, MAX_DF_KBB + 1):
        jc.restore_mutable(jp_gen, g, snap_kbb)
        seq = [GamePad(0, 0, 0)] * w + orig_kbb_tail + [GamePad(0x8000 if i%2==0 else 0, 0, 0) for i in range(12)]
        ent = []
        for p in seq:
            g.step_game(p); ent.append(p)
            if sj.level == 6 and sj.area == 1 and sj.stars >= 21 and sj.action == 0x1926:
                dfk = len(ent) - len(orig_kbb_tail)
                if dfk <= MAX_DF_KBB and sj.rng not in seen_exit:
                    seen_exit.add(sj.rng)
                    v18_exits.append((dfk, sj.rng, ent))
                break

    # Random short dust/punch/turn/crouch perturbations (0..12f) before grabbing star!
    for t in range(4000):
        if len(v18_exits) >= 260 or (time.time() - t0 > 12.0 and len(v18_exits) >= 120):
            break
        jc.restore_mutable(jp_gen, g, snap_kbb)
        n_pre = py_rng.randint(1, 10)
        pre = []
        for k in range(n_pre):
            btn = py_rng.choice([0, 0, 0, 0x2000, 0x4000])
            sx = py_rng.randint(-127, 127) if py_rng.random() < 0.7 else 0
            sy = py_rng.randint(-127, 127) if py_rng.random() < 0.7 else 0
            pre.append(GamePad(btn, sx, sy))
        # Walk back briefly toward star (1930, -4559) then Jump+GP just like orig_kbb_tail!
        seq = pre + orig_kbb_tail + [GamePad(0x8000 if i%2==0 else 0, 0, 0) for i in range(16)]
        ent = []
        for p in seq:
            g.step_game(p); ent.append(p)
            if sj.level == 6 and sj.area == 1 and sj.stars >= 21 and sj.action == 0x1926:
                dfk = len(ent) - len(orig_kbb_tail)
                if dfk <= MAX_DF_KBB and sj.rng not in seen_exit:
                    seen_exit.add(sj.rng)
                    v18_exits.append((dfk, sj.rng, ent))
                break
            if len(ent) > len(orig_kbb_tail) + MAX_DF_KBB:
                break

    v18_exits.sort(key=lambda x: x[0])
    by_dfk = {}
    for d, _, _ in v18_exits: by_dfk[d] = by_dfk.get(d, 0) + 1
    print(f"[{time.time()-t0:.1f}s] Harvested {len(v18_exits)} distinct legal V018 exits (df_kbb<={MAX_DF_KBB}): {sorted(by_dfk.items())}", flush=True)

    # Precompute DIALOG_005 snap_ins for every V018 exit!
    snaps = []
    for dfk, r_ex, kbb_t in v18_exits:
        jc.restore_mutable(jp_gen, g, snap_kbb)
        for p in kbb_t: g.step_game(p)
        for p in v19_pre: g.step_game(p)
        if sj.level == 9 and sj.dialog == 5:
            snaps.append((dfk, r_ex, kbb_t, jc.dump_mutable(jp_gen, g)))
    print(f"[{time.time()-t0:.1f}s] Precomputed {len(snaps)} DIALOG_005 snaps!", flush=True)

    # Phase 2: Sweep strictly by total df = df_kbb + w_dlg5 ASCENDING (0..32)!
    p1_cut = 1220
    p5_cut = 1555
    tail_p1 = v19_post[:p1_cut]
    tail_p25 = v19_post[p1_cut:p5_cut]
    tail_end = v19_post[p5_cut:]

    seen_ins = set()
    evaluated = 0
    aborted_p1 = 0
    best_non99 = (0, 999)

    for target_df in range(0, 34):
        if time.time() - t0 > 95.0:
            break
        n_at_df = 0
        for dfk, r_ex, kbb_t, snap_ins in snaps:
            if dfk > target_df:
                break
            if time.time() - t0 > 95.0:
                break
            w = target_df - dfk
            jc.restore_mutable(jp_gen, g, snap_ins)
            for _ in range(w):
                g.step_game(GamePad(0, 0, 0))
            key = (sj.rng, w)
            if key in seen_ins:
                continue
            seen_ins.add(key)
            evaluated += 1
            n_at_df += 1
            for p in tail_p1:
                g.step_game(p)
            if sj.coins < 72:
                aborted_p1 += 1
                continue
            for p in tail_p25:
                g.step_game(p)
            c5 = sj.coins
            if c5 >= 95:
                print(f"  [{time.time()-t0:5.1f}s eval={evaluated:4d}] df={target_df:+3d}f (kbb={dfk:+2d}, w5={w:2d}) r_ex={r_ex:#06x}: c_after_p5={c5}", flush=True)
            if c5 < 97:
                if (c5 + 2, -target_df) > (best_non99[0], -best_non99[1]):
                    best_non99 = (c5 + 2, target_df)
                continue
            for p in tail_end:
                g.step_game(p)
            ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
            if sj.level == 9 and sj.pos[1] > 4100 and ep == 1 and sj.coins >= 99:
                out_pads = list(p18[:CUT_F]) + kbb_t + v19_pre + [GamePad(0, 0, 0)] * w + v19_post
                jc.save_m64(str(OUT_SEED), hdr18, out_pads)
                print(f"\n*** JACKPOT WELD 99c!! df={target_df:+d}f (kbb={dfk:+d}, w5={w}) SAVED {OUT_SEED.name} len={len(out_pads)} coins={sj.coins} ep={ep} (SAVES {858+42-target_df}f vs v019_df42!!) ***", flush=True)
                return
        if target_df % 2 == 0 or n_at_df >= 50:
            print(f"  [{time.time()-t0:5.1f}s] Finished df={target_df:2d} (eval_at_df={n_at_df:3d}, total_eval={evaluated:4d}, best={best_non99})", flush=True)

    print(f"[{time.time()-t0:.1f}s] DONE eval={evaluated} (aborted_p1={aborted_p1}) best_non99={best_non99}", flush=True)

if __name__ == "__main__":
    main()
